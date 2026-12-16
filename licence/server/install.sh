#!/usr/bin/env bash
# Sets up, or updates, the activation server on this machine. Run as root. Keys and the certificate are made once and
# never replaced: a new licence key would end every licence already issued.
set -euo pipefail
PORT=${PORT:-8443}
KEYS=/root/.config/loupe-licence
HOME_DIR=/opt/loupe-activation
DB=/var/lib/loupe-activation/activation.db
REPO=$(cd "$(dirname "$0")/../.." && pwd)
umask 077
mkdir -p "$KEYS"
for name in licence release; do
  [ -s "$KEYS/$name.key" ] || openssl genpkey -algorithm ed25519 -out "$KEYS/$name.key"
done
if [ ! -s "$KEYS/tls.key" ] || [ ! -s "$KEYS/tls.crt" ]; then
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 -subj /CN=loupe-activation \
    -keyout "$KEYS/tls.key" -out "$KEYS/tls.crt" 2>/dev/null
fi

umask 022
# A new folder per install, swapped in at the end, so the running service never reads half-copied files.
NEW=$HOME_DIR/releases/$(date -u +%Y%m%d%H%M%S)
mkdir -p "$NEW/licence/server" "$NEW/backend"
cp "$REPO"/licence/server/{store,service,admin}.py "$NEW/licence/server/"
cp -r "$REPO/backend/loupe_licence" "$NEW/backend/"
[ -x "$HOME_DIR/venv/bin/python" ] || python3 -m venv "$HOME_DIR/venv"
"$HOME_DIR/venv/bin/pip" install --quiet -r "$REPO/licence/server/requirements.txt"
ln -sfn "$NEW" "$HOME_DIR/current"

cat > /etc/systemd/system/loupe-activation.service <<UNIT
[Unit]
Description=Loupe activation server (licences)
After=network-online.target
Wants=network-online.target

[Service]
DynamicUser=yes
StateDirectory=loupe-activation
StateDirectoryMode=0700
WorkingDirectory=$HOME_DIR/current/licence/server
Environment=LOUPE_ACTIVATION_DB=$DB
LoadCredential=licence.key:$KEYS/licence.key
LoadCredential=tls.key:$KEYS/tls.key
LoadCredential=tls.crt:$KEYS/tls.crt
ExecStart=$HOME_DIR/venv/bin/uvicorn service:app --factory --host 0.0.0.0 --port $PORT --ssl-keyfile %d/tls.key --ssl-certfile %d/tls.crt --no-server-header --limit-concurrency 50 --timeout-keep-alive 5
Restart=always
RestartSec=3
MemoryMax=300M
CPUQuota=50%
ProtectSystem=strict
ProtectHome=yes
PrivateDevices=yes
NoNewPrivileges=yes
CapabilityBoundingSet=
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
SystemCallFilter=@system-service

[Install]
WantedBy=multi-user.target
UNIT

# The database is made by the service; root's admin command only opens it (SQLite keeps the file's owner).
cat > /usr/local/sbin/loupe-licence <<CMD
#!/usr/bin/env bash
[ "\$(id -u)" = 0 ] || { echo "Run this with sudo." >&2; exit 1; }
cd $HOME_DIR/current/licence/server || exit 1
LOUPE_ACTIVATION_DB=$DB LOUPE_LICENCE_KEY=$KEYS/licence.key PYTHONDONTWRITEBYTECODE=1 exec $HOME_DIR/venv/bin/python admin.py "\$@"
CMD
chmod 755 /usr/local/sbin/loupe-licence

systemctl daemon-reload
systemctl enable --quiet loupe-activation
systemctl restart loupe-activation
for _ in $(seq 30); do
  if curl -fsS --cacert "$KEYS/tls.crt" --connect-to "loupe-activation:$PORT:127.0.0.1:$PORT" \
      "https://loupe-activation:$PORT/health" >/dev/null 2>&1; then
    echo "The activation server is running on port $PORT."
    exit 0
  fi
  sleep 1
done
echo "The activation server did not start:" >&2
journalctl -u loupe-activation -n 20 --no-pager >&2
exit 1
