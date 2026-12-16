#!/usr/bin/env bash
# Puts Autopsy on this machine: the command 'autopsy-cases' and an entry in the applications menu. Run as root.
# The image loupe-autopsy:4.23.1 must be loaded already, or lie beside this script as loupe-autopsy*.tar.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")"); image=loupe-autopsy:4.23.1
[ "$(id -u)" = 0 ] || { echo "Run this with sudo." >&2; exit 2; }
if ! docker image inspect "$image" >/dev/null 2>&1; then
  file=$(ls "$here"/loupe-autopsy*.tar* 2>/dev/null | head -1 || true)
  [ -n "$file" ] || { echo "The Autopsy image is not on this machine, and no loupe-autopsy*.tar lies beside this script." >&2; exit 1; }
  docker load -q -i "$file"
fi
data=/var/lib/loupe; [ ! -r /etc/loupe.conf ] || { . /etc/loupe.conf; data=${LOUPE_DATA:-$data}; }
install -m 755 "$here/autopsy.sh" /usr/local/lib/loupe-autopsy.sh
cat > /usr/local/bin/autopsy-cases <<WRAP
#!/usr/bin/env bash
# Opens Autopsy on the drive copies, read-only. Its cases are kept in a folder called autopsy-cases in your home.
[ "\$(id -u)" = 0 ] || exec sudo --preserve-env=DISPLAY,XAUTHORITY "\$0" "\$@"
home=\$(getent passwd "\${SUDO_UID:-0}" | cut -d: -f6)
exec bash /usr/local/lib/loupe-autopsy.sh "\${1:-$data/evidence-images}" "\${2:-\$home/autopsy-cases}"
WRAP
chmod 755 /usr/local/bin/autopsy-cases
mkdir -p /usr/local/share/applications
printf '[Desktop Entry]\nType=Application\nName=Autopsy\nComment=Open the drive copies by hand\nExec=autopsy-cases\nTerminal=true\nCategories=Utility;\n' \
  > /usr/local/share/applications/loupe-autopsy.desktop
docker run --rm --network none --entrypoint /bin/ls "$image" /opt/autopsy/bin/autopsy >/dev/null
echo "Autopsy is installed. Open it from the applications menu, or type: autopsy-cases"
