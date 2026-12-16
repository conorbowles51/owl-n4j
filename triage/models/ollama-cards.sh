#!/usr/bin/env bash
# One Ollama per card, from the Ollama already installed on the machine. No model is pulled again: both read one store.
#   the installed service  card 1  127.0.0.1:11434  pictures and pages
#   ollama-text.service    card 0  127.0.0.1:11435  text and meaning search
# Run as root. Safe to run again. "ollama-cards.sh remove" puts the machine back as it was.
set -euo pipefail
drop=/etc/systemd/system/ollama.service.d/loupe-card.conf
second=/etc/systemd/system/ollama-text.service
[ "$(id -u)" = 0 ] || { echo "Run this as root." >&2; exit 1; }
if [ "${1:-}" = remove ]; then
  systemctl disable --now ollama-text.service 2>/dev/null || true
  rm -f "$drop" "$second"; systemctl daemon-reload; systemctl restart ollama.service; echo "Removed."; exit 0
fi
systemctl cat ollama.service >/dev/null 2>&1 || { echo "Ollama is not installed as a service on this machine." >&2; exit 1; }
bin=$(command -v ollama)
user=$(systemctl show ollama.service -p User --value); user=${user:-root}
# The store: what the service already uses, else the installer's default.
store=$(systemctl show ollama.service -p Environment --value | tr ' ' '\n' | sed -n 's/^OLLAMA_MODELS=//p' | tail -1)
home=$(getent passwd "$user" | cut -d: -f6)
store=${store:-$home/.ollama/models}
[ -d "$store/manifests" ] || { echo "No models in $store. Pull the models first." >&2; exit 1; }
common='Environment=OLLAMA_NUM_PARALLEL=1
Environment=OLLAMA_MAX_LOADED_MODELS=2
Environment=OLLAMA_KEEP_ALIVE=1h
Environment=OLLAMA_MAX_QUEUE=512
Environment=OLLAMA_NO_CLOUD=1
Environment=OLLAMA_NOPRUNE=1
Environment=OLLAMA_FLASH_ATTENTION=1
Environment=OLLAMA_KV_CACHE_TYPE=q8_0'
mkdir -p "$(dirname "$drop")"
cat > "$drop" <<EOF
[Service]
Environment=OLLAMA_HOST=127.0.0.1:11434
Environment=ROCR_VISIBLE_DEVICES=1
$common
EOF
cat > "$second" <<EOF
[Unit]
Description=Ollama on the first card (text and meaning search)
After=network-online.target ollama.service
[Service]
ExecStart=$bin serve
User=$user
Restart=always
RestartSec=3
Environment=HOME=$home
Environment=PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
Environment=OLLAMA_MODELS=$store
Environment=OLLAMA_HOST=127.0.0.1:11435
Environment=ROCR_VISIBLE_DEVICES=0
$common
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl restart ollama.service
systemctl enable --now ollama-text.service
systemctl restart ollama-text.service
for port in 11434 11435; do
  for _ in $(seq 30); do curl -fsS "http://127.0.0.1:$port/api/version" >/dev/null 2>&1 && break; sleep 1; done
  curl -fsS "http://127.0.0.1:$port/api/version" >/dev/null || { echo "Ollama on port $port did not start. See: journalctl -u ollama-text -u ollama" >&2; exit 1; }
  echo "port $port: $(curl -fsS "http://127.0.0.1:$port/api/tags" | grep -o '"name":"[^"]*"' | wc -l) models"
done
