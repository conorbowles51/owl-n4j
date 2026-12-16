#!/usr/bin/env python3
"""Gives the install package to one machine through a private link that works once and expires.

  sudo python3 send_package.py PACKAGE-FOLDER --address PUBLIC-ADDRESS [--port 8444] [--days 3] [--state FOLDER]

Prints the command for the client's machine, and serves the files of the signed package until that machine has every one
of them and says so, or the days are over.

- The link holds 256 random bits. Any other request gets the same empty "not found", and nothing is listed.
- The first machine that asks with the right link is the only one served.
- The command pins our key, so the download fails when anything else answers in our place.
- A broken download goes on where it stopped, also after a restart of either side. The same command is given again.
- The receiving script checks our signature first, then every file against the signed list, and fetches a damaged file
  again by itself.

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
SIGNED = ('signing.pub', 'MANIFEST.sha256.sig', 'MANIFEST.sha256')  # fetched first, so the rest can be checked

# What runs on the other machine. It is safe to stop and to run again.
RECEIVE = r'''#!/usr/bin/env bash
set -u
url=__URL__; pin=__PIN__; files=__FILES__; total=__TOTAL__
to=$PWD/loupe-install; parts=$PWD/loupe-install.part; mkdir -p "$to" "$parts"
stop(){ echo "STOPPED: $1" >&2; exit 1; }
size(){ stat -c %s "$1" 2>/dev/null || echo 0; }
ask(){ curl -f -k -sS --pinnedpubkey "$pin" --connect-timeout 30 --speed-limit 1000 --speed-time 60 "$@"; }
exec 9> "$parts/.lock"; flock -n 9 || stop "this download is already running in another window."
have=$(( $(du -sb "$to" | cut -f1) + $(du -sb "$parts" | cut -f1) )); free=$(df --output=avail -B1 . | tail -1)
[ $((total - have)) -lt "$free" ] || stop "the package needs $((total / 1000000000 + 1)) GB here, and this disk has $((free / 1000000000)) GB free."
fetch(){ # number, size, place: goes on from what is there, for as long as it takes
  local rc got
  [ "$2" != 0 ] || : > "$3"
  until [ "$(size "$3")" = "$2" ]; do
    [ "$(size "$3")" -lt "$2" ] || rm -f "$3"
    ask -C - -o "$3" "$url/f/$1"; rc=$?
    case $rc in
      0) ;;
      22) stop "the link no longer works. Ask for a new one. What has arrived is kept, and the new download goes on from here.";;
      90) stop "the answer did not come from us. Do not go on, and tell us.";;
      23) stop "this disk cannot be written to.";;
      *) got=$(size "$3"); echo "  the connection broke at $((got / 1000000)) MB. Trying again in 10 seconds."; sleep "${LOUPE_WAIT:-10}";;
    esac
  done
}
started=$SECONDS; n=0; arrived=0
while IFS=$'\t' read -r mode bytes path <&3; do
  part=$parts/$n; place=$to/$path; tries=0
  want=$(grep -F "  $path" "$to/MANIFEST.sha256" 2>/dev/null | awk -v p="$path" 'substr($0, 67) == p {print $1}')
  if [ $n -lt 3 ]; then
    rm -f "$part"; fetch $n "$bytes" "$part"
    mkdir -p "$(dirname "$place")"; mv -f "$part" "$place"
    if [ $n = 2 ]; then
      openssl pkeyutl -verify -pubin -inkey "$to/signing.pub" -rawin -in "$to/MANIFEST.sha256" -sigfile "$to/MANIFEST.sha256.sig" >/dev/null 2>&1 \
        || stop "the file list was not signed by us. Do not go on, and tell us."
      echo "File list signed with key $(openssl pkey -pubin -in "$to/signing.pub" -outform DER | sha256sum | cut -c1-16)."
    fi
  else
    [ -n "$want" ] || stop "$path is not in the signed list."
    until [ -f "$place" ] && [ "$(size "$place")" = "$bytes" ] && [ "$(sha256sum < "$place" | cut -c1-64)" = "$want" ]; do
      [ $tries -lt 3 ] || stop "$path arrived damaged three times."
      rm -f "$place"; tries=$((tries + 1)); fetch $n "$bytes" "$part"
      mkdir -p "$(dirname "$place")"; mv -f "$part" "$place"
    done
    chmod "$mode" "$place"
  fi
  n=$((n + 1)); arrived=$((arrived + bytes))
  echo "$(date +%H:%M:%S)  $n of $files  $((arrived / 1000000)) of $((total / 1000000)) MB checked  $path"
done 3< <(ask "$url/list")
[ $n = "$files" ] || stop "the list of files did not arrive. Run the same command again."
# What an earlier package left here and this one does not hold.
(cd "$to" && find . -type f ! -name 'MANIFEST.sha256*' -printf '%P\n' | sort | comm -23 - <(cut -c67- MANIFEST.sha256 | sort)) | while IFS= read -r old; do
  echo "Removed, not in this package: $old"; rm -f "$to/$old"
done
ask "$url/done" >/dev/null; rm -rf "$parts"
echo "The package is complete: $files files in $to, every one checked, in $(( (SECONDS - started) / 60 )) minutes."
'''


class Link:
    """The files of one package, what has been sent of them, and to whom."""

    def __init__(self, folder, token, expires):
        folder = Path(folder)
        listed = [line[66:] for line in (folder / 'MANIFEST.sha256').read_text().splitlines()]
        self.names = [*SIGNED, *(name for name in listed if name not in SIGNED)]
        self.files = [folder / name for name in self.names]
        self.sizes = [path.stat().st_size for path in self.files]
        self.token, self.expires, self.receive = token, expires, ''
        self.machine, self.lock, self.done, self.bytes = None, threading.Lock(), threading.Event(), 0

    def allows(self, asked, machine):
        if self.done.is_set() or time.time() > self.expires or not hmac.compare_digest(asked.encode(), self.token.encode()):
            return False
        with self.lock:
            self.machine = self.machine or machine
            return self.machine == machine

    def list(self):
        return ''.join(f'{path.stat().st_mode & 0o777:o}\t{size}\t{name}\n'
                       for path, size, name in zip(self.files, self.sizes, self.names))


def handler(link):
    class Handler(http.server.BaseHTTPRequestHandler):
        server_version, sys_version, protocol_version, timeout = 'server', '', 'HTTP/1.1', 120

        def refuse(self, status=404):
            self.send_response(status)
            self.send_header('Content-Length', '0')
            self.send_header('Connection', 'close')
            self.end_headers()

        def text(self, text):
            body = text.encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            asked = re.fullmatch(r'/([A-Za-z0-9_-]{20,100})/(get|list|done|f/(\d{1,6}))', self.path)
            if not asked or not link.allows(asked[1], self.client_address[0]):
                return self.refuse()
            if asked[2] == 'get':
                return self.text(link.receive)
            if asked[2] == 'list':
                return self.text(link.list())
            if asked[2] == 'done':
                self.text('')
                return link.done.set()
            number = int(asked[3])
            if number >= len(link.files):
                return self.refuse()
            size, start, wanted = link.sizes[number], 0, self.headers.get('Range')
            if wanted:
                part = re.fullmatch(r'bytes=(\d+)-', wanted)
                if not part or int(part[1]) >= size:
                    return self.refuse(416)
                start = int(part[1])
            self.send_response(206 if wanted else 200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Length', str(size - start))
            self.send_header('Accept-Ranges', 'bytes')
            if wanted:
                self.send_header('Content-Range', f'bytes {start}-{size - 1}/{size}')
            self.end_headers()
            with link.files[number].open('rb') as f:
                f.seek(start)
                while block := f.read(BLOCK):
                    self.wfile.write(block)
                    with link.lock:
                        link.bytes += len(block)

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
    """One line for the other machine. The same line again goes on where it stopped."""
    return (f'curl -f -k -sS --pinnedpubkey "sha256//{pin}" -o get-loupe.sh https://{address}:{port}/{token}/get'
            ' && bash get-loupe.sh')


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
    key, cert, pin = certificate(args.state)
    token = secrets.token_urlsafe(32)
    link = Link(args.package, token, time.time() + args.days * 86400)
    link.receive = (RECEIVE.replace('__URL__', f'https://{args.address}:{args.port}/{token}').replace('__PIN__', f'sha256//{pin}')
                    .replace('__FILES__', str(len(link.files))).replace('__TOTAL__', str(sum(link.sizes))))
    server = serve(link, key, cert, args.port)
    print(f'{len(link.files)} files, {sum(link.sizes) / 1e9:.1f} GB, for one machine, until '
          f'{time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(link.expires))}.\n'
          f'This is the whole command for the other machine. It holds the private link:\n\n{command(args.address, args.port, token, pin)}\n',
          flush=True)
    began, before = time.time(), 0
    while not link.done.wait(60):
        if link.bytes != before:
            print(f'{time.strftime("%H:%M")} sent {link.bytes / 1e9:.2f} GB, {(link.bytes - before) / 60e6:.1f} MB a second', flush=True)
            before = link.bytes
        if time.time() > link.expires:
            print('The days are over. The link no longer works.')
            return 1
    time.sleep(2)
    server.shutdown()
    print(f'The other machine has every file and has checked it ({link.bytes / 1e9:.2f} GB in {(time.time() - began) / 60:.0f} minutes). '
          'The link no longer works.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
