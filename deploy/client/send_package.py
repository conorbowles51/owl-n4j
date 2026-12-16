#!/usr/bin/env python3
"""Gives the install package to one machine through a private link that works once and expires.

  sudo python3 send_package.py PACKAGE-FOLDER --address PUBLIC-ADDRESS [--port 8444] [--days 3] [--state FOLDER]

Packs the folder into one file, prints the command for the client's machine, and serves until the file has been fetched
or the days are over. Then it stops, and the packed file is deleted.

- The link holds 256 random bits. Any other request gets the same empty "not found", and nothing is listed.
- The first machine that asks with the right link is the only one served. A broken download goes on where it stopped.
- The command pins our key, so the download fails when anything else answers in our place.
- What arrives is checked again by install.sh, against the file list we signed.

Only the Python standard library and openssl are used. The port must be open in the firewall while this runs."""
import argparse
import base64
import hashlib
import hmac
import http.server
import os
import re
import secrets
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

BLOCK = 1 << 20


class Link:
    """What has been sent of the one file, and to whom."""

    def __init__(self, path, token, expires):
        self.path, self.token, self.expires = Path(path), token, expires
        self.size, self.machine, self.lock = self.path.stat().st_size, None, threading.Lock()
        self.reached, self.done = 0, threading.Event()  # every byte up to `reached` was sent

    def allows(self, asked, machine):
        if self.done.is_set() or time.time() > self.expires or not hmac.compare_digest(asked.encode(), self.token.encode()):
            return False
        with self.lock:
            self.machine = self.machine or machine
            return self.machine == machine

    def sent(self, start, end):
        with self.lock:
            if start <= self.reached:
                self.reached = max(self.reached, end)
            if self.reached >= self.size:
                self.done.set()


def handler(link):
    class Handler(http.server.BaseHTTPRequestHandler):
        server_version, sys_version, protocol_version, timeout = 'server', '', 'HTTP/1.1', 120

        def refuse(self, status=404):
            self.send_response(status)
            self.send_header('Content-Length', '0')
            self.send_header('Connection', 'close')
            self.end_headers()

        def do_GET(self):
            asked = re.fullmatch(r'/([A-Za-z0-9_-]{20,100})/loupe-install\.tar', self.path)
            if not asked or not link.allows(asked[1], self.client_address[0]):
                return self.refuse()
            start, wanted = 0, self.headers.get('Range')
            if wanted:
                part = re.fullmatch(r'bytes=(\d+)-', wanted)
                if not part or int(part[1]) >= link.size:
                    return self.refuse(416)
                start = int(part[1])
            self.send_response(206 if wanted else 200)
            self.send_header('Content-Type', 'application/x-tar')
            self.send_header('Content-Length', str(link.size - start))
            self.send_header('Accept-Ranges', 'bytes')
            if wanted:
                self.send_header('Content-Range', f'bytes {start}-{link.size - 1}/{link.size}')
            self.end_headers()
            at = start
            with link.path.open('rb') as f:
                f.seek(start)
                while block := f.read(BLOCK):
                    self.wfile.write(block)
                    at += len(block)
                    if at < link.size:
                        link.sent(start, at)
            self.wfile.flush()
            link.sent(start, at)

        def log_message(self, form, *args):  # the link itself is never written to a log
            print(time.strftime('%Y-%m-%d %H:%M:%S'), self.client_address[0], args[1] if len(args) > 1 else '', flush=True)
    return Handler


def certificate(folder):
    key, cert = folder / 'download.key', folder / 'download.crt'
    if not key.exists() or not cert.exists():
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-days', '30',
                        '-subj', '/CN=loupe-download', '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True)
        key.chmod(0o600)
    public = subprocess.run(['openssl', 'pkey', '-in', str(key), '-pubout', '-outform', 'DER'], check=True, capture_output=True).stdout
    return key, cert, base64.b64encode(hashlib.sha256(public).digest()).decode()


def serve(link, key, cert, port, host='0.0.0.0'):
    """A running server and its thread."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key)

    class Server(http.server.ThreadingHTTPServer):
        def finish_request(self, request, address):  # the handshake runs in the request's own thread
            request.settimeout(30)
            with context.wrap_socket(request, server_side=True) as secure:
                self.RequestHandlerClass(secure, address, self)

        def handle_error(self, request, address):  # a broken connection or a scanner is one line, not a trace
            print(time.strftime('%Y-%m-%d %H:%M:%S'), address[0], type(sys.exc_info()[1]).__name__, flush=True)
    server = Server((host, port), handler(link))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def command(address, port, token, pin):
    return (f'curl -f -k --pinnedpubkey "sha256//{pin}" -C - --retry 20 --retry-all-errors -o loupe-install.tar '
            f'https://{address}:{port}/{token}/loupe-install.tar && tar -xf loupe-install.tar')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('package', type=Path)
    parser.add_argument('--address', required=True)
    parser.add_argument('--port', type=int, default=8444)
    parser.add_argument('--days', type=float, default=3)
    parser.add_argument('--state', type=Path, default=Path('/root/.config/loupe-release'))
    args = parser.parse_args()
    if not (args.package / 'MANIFEST.sha256.sig').is_file():
        parser.error('that folder is not a signed package')
    os.umask(0o077)
    args.state.mkdir(parents=True, exist_ok=True)
    packed = args.package.resolve().with_name(args.package.resolve().name + '.sending.tar')
    print('Packing', flush=True)
    subprocess.run(['tar', '--owner=0', '--group=0', '--transform', f's/^{re.escape(args.package.resolve().name)}/loupe-install/',
                    '-C', str(args.package.resolve().parent), '-cf', str(packed), args.package.resolve().name], check=True)
    try:
        key, cert, pin = certificate(args.state)
        token = secrets.token_urlsafe(32)
        link = Link(packed, token, time.time() + args.days * 86400)
        server = serve(link, key, cert, args.port)
        print(f'{link.size / 1e9:.1f} GB, one download, until {time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(link.expires))}.\n'
              f'Send this by a private message. It is the whole command for the other machine:\n\n{command(args.address, args.port, token, pin)}\n',
              flush=True)
        while not link.done.wait(30):
            if time.time() > link.expires:
                print('The days are over. The link no longer works.')
                return 1
        time.sleep(5)
        server.shutdown()
        print('The package was fetched. The link no longer works.')
        return 0
    finally:
        packed.unlink(missing_ok=True)


if __name__ == '__main__':
    sys.exit(main())
