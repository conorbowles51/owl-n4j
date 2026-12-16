#!/usr/bin/env bash
# Checks whether this machine is ready for the local install. It changes nothing: it installs nothing, starts no
# service, mounts no disk and opens no drive. It writes one folder of results and prints where it is.
#
#   bash preflight.sh [--profile rocm|cpu] [--out FOLDER] [--data FOLDER] [--activation-host HOST[:PORT]]
#                     [--evidence-gb N] [--offline] [--benchmark]
#
#   --profile          rocm (the two AMD cards, the default) or cpu
#   --data             where models, databases and case files will live (default /var/lib/loupe)
#   --evidence-gb      total size of the drives to be imaged, so the space check can include their copies
#   --activation-host  the activation server, to check that this machine reaches it
#   --offline          skip every internet check
#   --benchmark        after the install: time each model role on the dummy evidence
#
# Exit 0: nothing stops the install. Exit 1: at least one line says STOP. Exit 2: the command was wrong.
# The report holds no serial number, user name, host name or file name from any drive.
set -uo pipefail

PROFILE=rocm; OUT=""; DATA=/var/lib/loupe; EVIDENCE_GB=""; ACTIVATION=""; OFFLINE=0; BENCH=0
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROC="${PREFLIGHT_PROC:-/proc}"; SYS="${PREFLIGHT_SYS:-/sys}"; OSREL="${PREFLIGHT_OS_RELEASE:-/etc/os-release}"
DEV="${PREFLIGHT_DEV:-/dev}"

usage(){ sed -n '2,19p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }
need(){ [ $# -ge 2 ] && [ -n "$2" ] || { echo "$1 needs a value" >&2; exit 2; }; }
while [ $# -gt 0 ]; do
  case "$1" in
    --profile) need "$@"; PROFILE=$2; shift 2 ;;
    --out) need "$@"; OUT=$2; shift 2 ;;
    --data) need "$@"; DATA=$2; shift 2 ;;
    --evidence-gb) need "$@"; EVIDENCE_GB=$2; shift 2 ;;
    --activation-host) need "$@"; ACTIVATION=$2; shift 2 ;;
    --offline) OFFLINE=1; shift ;;
    --benchmark) BENCH=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done
case "$PROFILE" in rocm|cpu) ;; *) echo "--profile is rocm or cpu" >&2; exit 2 ;; esac
case "$EVIDENCE_GB" in ''|*[!0-9]*) [ -z "$EVIDENCE_GB" ] || { echo "--evidence-gb is a whole number" >&2; exit 2; } ;; esac

OUT="${OUT:-$PWD/preflight-$(date -u +%Y%m%d-%H%M%S)}"
mkdir -p "$OUT" || { echo "Cannot write to $OUT" >&2; exit 2; }
REPORT="$OUT/report.txt"; ROWS="$OUT/results.tsv"; : > "$REPORT"; printf 'result\tcheck\tfound\twhat to do\n' > "$ROWS"
STOPS=0; CHECKS=0; OKS=0

line(){ printf '%s\n' "$*" | tee -a "$REPORT"; }
result(){ # result <OK|CHECK|STOP> <what was checked> <what was found> [what to do]
  printf '%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "${4:-}" >> "$ROWS"
  line "$(printf '%-6s %s: %s' "$1" "$2" "$3")"
  [ -z "${4:-}" ] || line "       $4"
  case "$1" in OK) OKS=$((OKS+1)) ;; CHECK) CHECKS=$((CHECKS+1)) ;; STOP) STOPS=$((STOPS+1)) ;; esac
}
have(){ command -v "$1" >/dev/null 2>&1; }
quick(){ timeout -k 2 "${LIMIT:-15}" "$@" 2>/dev/null; }

line "Readiness check, $(date -u '+%Y-%m-%d %H:%M') UTC, profile $PROFILE"
line ""

# --- the system ------------------------------------------------------------------------------------------------
os_id=$(. "$OSREL" 2>/dev/null; echo "${ID:-}"); os_ver=$(. "$OSREL" 2>/dev/null; echo "${VERSION_ID:-}")
os_name=$(. "$OSREL" 2>/dev/null; echo "${PRETTY_NAME:-unknown}")
if [ "$os_id" = ubuntu ] && [ "$os_ver" = 24.04 ]; then
  result OK "Linux version" "$os_name"
else
  result STOP "Linux version" "$os_name" "The install script supports Ubuntu 24.04 only. Tell us before the install day."
fi
kernel=$(uname -r); kv=${kernel%%-*}; kmaj=${kv%%.*}; kmin=${kv#*.}; kmin=${kmin%%.*}
if [ "$PROFILE" = cpu ]; then
  result OK "Kernel" "$kernel"
elif [ "$kmaj.$kmin" = 6.8 ] || [ "$kmaj.$kmin" = 6.17 ]; then
  result OK "Kernel" "$kernel, on AMD's supported list for Ubuntu 24.04"
elif [ "$kmaj" -gt 6 ] || { [ "$kmaj" = 6 ] && [ "$kmin" -ge 8 ]; }; then
  result CHECK "Kernel" "$kernel" "AMD lists 6.8 and 6.17 for Ubuntu 24.04. This one may work; the card checks below decide."
else
  result STOP "Kernel" "$kernel" "Too old for these cards. Run: sudo apt install linux-generic-hwe-24.04, then restart."
fi
arch=$(uname -m)
[ "$arch" = x86_64 ] && result OK "Processor type" "$arch" || result STOP "Processor type" "$arch" "The install needs x86_64."
cores=$(nproc 2>/dev/null || echo 0)
min_cores=16; [ "$PROFILE" = cpu ] && min_cores=4
[ "$cores" -ge "$min_cores" ] && result OK "Processor threads" "$cores" \
  || result CHECK "Processor threads" "$cores" "At least $min_cores are planned for. Everything runs, but slower."
mem_gb=$(awk '/^MemTotal:/{printf "%d", $2/1000/1000}' "$PROC/meminfo" 2>/dev/null); mem_gb=${mem_gb:-0}
min_mem=100; low_mem=48; [ "$PROFILE" = cpu ] && { min_mem=28; low_mem=15; }
if [ "$mem_gb" -ge "$min_mem" ]; then result OK "Memory" "$mem_gb GB"
elif [ "$mem_gb" -ge "$low_mem" ]; then result CHECK "Memory" "$mem_gb GB" "$min_mem GB or more is planned for."
else result STOP "Memory" "$mem_gb GB" "At least $low_mem GB is needed."; fi
if have timedatectl; then
  if [ "$(quick timedatectl show -p NTPSynchronized --value)" = yes ]; then result OK "Clock" "set from the internet"
  else result CHECK "Clock" "not set from the internet" "The licence refuses a clock that runs backwards. Set the right time before activating."; fi
fi
if [ "$(id -u)" = 0 ]; then result OK "Administrator rights" "running as root"
elif id -nG 2>/dev/null | tr ' ' '\n' | grep -qxE 'sudo|admin|wheel'; then result OK "Administrator rights" "this user can use sudo"
else result CHECK "Administrator rights" "this user is not in the sudo group" "The install needs an administrator password on the day."; fi
if have mokutil && quick mokutil --sb-state | grep -qi 'enabled'; then
  result CHECK "Secure Boot" "on" "AMD's driver may need its key accepted on a blue screen at the next restart. Have a keyboard and screen on the machine."
fi

# --- the graphics cards ------------------------------------------------------------------------------------------
if [ "$PROFILE" = rocm ]; then
  # 1002 is AMD. Display and accelerator devices only, read from the kernel's own list.
  cards=0; small=0
  for d in "$SYS"/bus/pci/devices/*; do
    [ -r "$d/vendor" ] && [ -r "$d/class" ] || continue
    [ "$(cat "$d/vendor")" = 0x1002 ] || continue
    case "$(cat "$d/class")" in 0x03*|0x12*) ;; *) continue ;; esac
    # The memory size is known only once the driver is loaded; until then every AMD display device is counted.
    vram=$(cat "$d/mem_info_vram_total" 2>/dev/null || echo unknown)
    if [ "$vram" != unknown ] && [ "$vram" -lt 30000000000 ]; then small=$((small+1)); else cards=$((cards+1)); fi
  done
  if [ "$cards" -ge 2 ]; then result OK "AMD cards in the machine" "$cards$([ "$small" -gt 0 ] && echo ", and $small smaller one that is not used")"
  elif [ "$cards" = 1 ]; then result STOP "AMD cards in the machine" "1 of 2" "Check that the second card is seated and has power."
  else result STOP "AMD cards in the machine" "none of the two large cards found" "Check the cards and their power cables."; fi
  if [ -d "$SYS/module/amdgpu" ]; then
    drv=$(cat "$SYS/module/amdgpu/version" 2>/dev/null); built_in=""; [ -n "$drv" ] || built_in="the one in the kernel"
    result OK "AMD driver" "loaded, ${drv:+version $drv}${built_in}"
  else result CHECK "AMD driver" "not loaded" "The install script installs it; the machine then needs one restart."; fi
  if [ -e "$DEV/kfd" ] && ls "$DEV"/dri/renderD* >/dev/null 2>&1; then result OK "Card devices" "present"
  else result CHECK "Card devices" "not present yet" "They appear once the AMD driver is installed and the machine has restarted."; fi
  rocminfo=$(command -v rocminfo || ls /opt/rocm/bin/rocminfo 2>/dev/null || true)
  if [ -n "$rocminfo" ]; then
    n=$(LIMIT=30 quick "$rocminfo" | grep -cE '^ *Name: +gfx1201 *$')
    if [ "$n" -ge 2 ]; then result OK "ROCm" "sees $n R9700-class cards (gfx1201)"
    else result STOP "ROCm" "sees $n of 2 R9700-class cards (gfx1201)" "If this user is not in the render and video groups, add them and sign in again. Otherwise follow the runbook, 'A card is missing'."; fi
  else result CHECK "ROCm" "not installed" "The install script installs it."; fi
fi

# --- Docker -----------------------------------------------------------------------------------------------------
docker_root=/var/lib/docker
if have docker; then
  if info=$(quick docker info --format '{{.ServerVersion}}|{{.DockerRootDir}}') && [ -n "$info" ]; then
    result OK "Docker" "running, version ${info%%|*}"; docker_root=${info#*|}
    if quick docker compose version >/dev/null; then result OK "Docker Compose" "$(quick docker compose version --short)"
    else result CHECK "Docker Compose" "missing" "The install script adds it."; fi
    if command -v docker | grep -q /snap/; then
      result STOP "Docker package" "installed from snap" "The snap version cannot reach the cards. Remove it with: sudo snap remove docker"
    fi
  else result CHECK "Docker" "installed, but this user cannot reach it" "Run this check with sudo to see more."; fi
else result CHECK "Docker" "not installed" "The install script installs it."; fi
busy=$( (have ss && ss -Hltn || true) 2>/dev/null | awk '{print $4}' | sed 's/.*://' | sort -un)
for p in ${PREFLIGHT_PORTS:-8443 8000 5432 7687 6379 11434 11435}; do
  # The Ollama that comes with the models uses 11434; the install script stops it and runs one server per card.
  [ "$p" = 11434 ] && have systemctl && quick systemctl is-active --quiet ollama && continue
  printf '%s\n' "$busy" | grep -qx "$p" && taken="${taken:-} $p"
done
[ -z "${taken:-}" ] && result OK "Network ports" "free" \
  || result CHECK "Network ports" "already in use:$taken" "Another program uses them. The install script names any it needs and stops."

# --- the models ---------------------------------------------------------------------------------------------------
# A model's digest is the SHA-256 of its manifest, so the files on disk are checked without starting Ollama.
MODELS_GB=0; missing_gb=0
if [ "$PROFILE" = rocm ] && [ -r "$HERE/models.lock" ]; then
  if have ollama; then result OK "Ollama" "$(quick ollama --version | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1)"
  else result CHECK "Ollama" "not installed" "The install script brings its own. Models already pulled are used where they are."; fi
  store=""; hidden=""
  for d in "${OLLAMA_MODELS:-}" ${PREFLIGHT_STORES:-/usr/share/ollama/.ollama/models /var/lib/ollama/models "$HOME/.ollama/models" "$DATA/ollama/models"}; do
    [ -n "$d" ] || continue
    if [ -d "$d/manifests" ] && [ -r "$d/manifests" ]; then store=$d; break; fi
    [ -d "$(dirname "$(dirname "$d")")" ] && [ ! -x "$(dirname "$d")" ] && hidden=$d
  done
  if [ -n "$store" ]; then result OK "Model folder" "$store"
  elif [ -n "$hidden" ]; then result CHECK "Model folder" "this user cannot read $hidden" "Run this check with sudo to see the models."; fi
  while IFS=$'\t' read -r name digest needed gb; do
    case "$name" in ''|'#'*) continue ;; esac
    gb=${gb%%.*}; f="$store/manifests/registry.ollama.ai/library/${name%%:*}/${name##*:}"
    level=CHECK; get="Run: ollama pull $name"
    if [ -z "$store" ] || [ ! -r "$f" ]; then
      missing_gb=$((missing_gb + gb + 1))
      [ "$needed" = yes ] && result CHECK "Model $name" "not here yet, $gb GB" "$get" \
        || result CHECK "Model $name" "not here, $gb GB. Optional" "$get"
      continue
    fi
    found=$(sha256sum "$f" | cut -d' ' -f1); short=""
    # Every part the manifest names must be on disk at its full size: a pull that stopped leaves one short.
    while read -r part size; do
      have_size=$(stat -c %s "$store/blobs/sha256-$part" 2>/dev/null || echo 0)
      [ "$have_size" = "$size" ] || short=1
    done < <(grep -oE '"digest":"sha256:[0-9a-f]{64}","size":[0-9]+' "$f" | sed -E 's/"digest":"sha256:([0-9a-f]+)","size":([0-9]+)/\1 \2/')
    if [ -n "$short" ]; then result CHECK "Model $name" "part of it is missing" "$get"
    elif [ "$found" = "$digest" ]; then result OK "Model $name" "complete, the version we tested"
    else result CHECK "Model $name" "another version (${found:0:12}, we tested ${digest:0:12})" "Tell us. The results are recorded under the version that made them."; fi
  done < "$HERE/models.lock"
fi

# --- disk space -------------------------------------------------------------------------------------------------
parent(){ local p=$1; while [ ! -d "$p" ]; do p=$(dirname "$p"); done; echo "$p"; }
free_gb(){ df -PB1000000000 "$(parent "$1")" 2>/dev/null | awk 'NR==2{print $4}'; }
same_fs(){ [ "$(df -P "$(parent "$1")" | awk 'NR==2{print $1}')" = "$(df -P "$(parent "$2")" | awk 'NR==2{print $1}')" ]; }
# Model sizes are read from the model library: 110 GB in all, 43 GB of it the optional large one; models already here
# are not counted again. The other figures are planning room: program images 60 GB, databases and working files 100 GB.
models=$missing_gb; images=60; work=100
[ -r "$HERE/models.lock" ] || models=110
[ "$PROFILE" = cpu ] && { models=15; work=30; }
need_data=$((models + work + ${EVIDENCE_GB:-0} * 2))
data_free=$(free_gb "$DATA"); root_free=$(free_gb "$docker_root"); data_free=${data_free:-0}; root_free=${root_free:-0}
if same_fs "$DATA" "$docker_root"; then need_data=$((need_data + images)); fi
words="$data_free GB free, $need_data GB planned"
fix="Choose a larger disk with --data FOLDER, or leave out the optional large model (43 GB)."
if [ "$data_free" -ge "$need_data" ]; then result OK "Space for models, databases and drive copies ($DATA)" "$words"
elif [ "$data_free" -ge $((need_data - 43)) ] && [ "$PROFILE" = rocm ]; then result CHECK "Space for models, databases and drive copies ($DATA)" "$words" "$fix"
else result STOP "Space for models, databases and drive copies ($DATA)" "$words" "$fix"; fi
if ! same_fs "$DATA" "$docker_root"; then
  [ "$root_free" -ge "$images" ] && result OK "Space for program images ($docker_root)" "$root_free GB free, $images GB planned" \
    || result STOP "Space for program images ($docker_root)" "$root_free GB free, $images GB planned" "Free some space on that disk."
fi
[ -n "$EVIDENCE_GB" ] || result CHECK "Space for the drive copies" "not counted" "Run again with --evidence-gb and the total size of the drives. Each drive needs up to twice its size: the copy, and the files taken out of it."

# --- protecting the evidence ------------------------------------------------------------------------------------
# A desktop that mounts a drive as soon as it is plugged in writes to it. Nothing here touches a drive.
if have gsettings; then
  am=$(quick gsettings get org.gnome.desktop.media-handling automount)
  case "$am" in
    false) result OK "Automatic mounting of plugged-in drives" "off for this user" ;;
    true) result CHECK "Automatic mounting of plugged-in drives" "ON for this user" "Plug in no evidence drive until this is off. The install script turns it off for the whole machine. Use a write-blocker as well." ;;
    *) result CHECK "Automatic mounting of plugged-in drives" "could not be read" "Plug in no evidence drive until the install script has run. Use a write-blocker." ;;
  esac
fi
if have lsblk; then
  line ""; line "Drives this machine has now (size, kind, connection). Nothing on them was read:"
  quick lsblk -dnP -e 7,11 -o NAME,SIZE,ROTA,TRAN,RO | while read -r row; do
    f(){ printf '%s' "$row" | sed -n "s/.*\b$1=\"\([^\"]*\)\".*/\1/p"; }
    kind="solid state"; [ "$(f ROTA)" = 1 ] && kind="hard disk"; mode=writable; [ "$(f RO)" = 1 ] && mode="read-only"
    echo "       $(f NAME)  $(f SIZE)  $kind  $(f TRAN)  $mode"
  done | tee -a "$REPORT"
  line ""
fi

# --- the internet -----------------------------------------------------------------------------------------------
reach(){ # reach <name> <url> <level when it fails> <what to do>
  local code; code=$(curl -sS -o /dev/null -m 15 -w '%{http_code}' "$2" 2>/dev/null)
  if [ -n "$code" ] && [ "$code" != 000 ]; then result OK "Reaches $1" "yes"; else result "$3" "Reaches $1" "no" "$4"; fi
}
if [ "$OFFLINE" = 1 ]; then result CHECK "Internet" "not checked"
elif ! have curl; then result CHECK "Internet" "not checked, curl is missing" "sudo apt install curl"
else
  bring="Tell us before the day: we then bring these files on the install disk."
  reach "the model library" https://registry.ollama.ai/v2/ CHECK "$bring"
  [ "$PROFILE" = cpu ] || reach "AMD's driver files" https://repo.radeon.com/amdgpu-install/ CHECK "$bring"
  reach "Docker's packages" https://download.docker.com/linux/ubuntu/ CHECK "$bring"
  reach "Ubuntu's packages" http://archive.ubuntu.com/ubuntu/ CHECK "$bring"
  if [ -n "$ACTIVATION" ]; then
    # A certificate this machine does not know is expected: the licence client checks its own pinned copy.
    code=$(curl -sSk -o /dev/null -m 15 -w '%{http_code}' "https://$ACTIVATION/" 2>/dev/null)
    if [ -n "$code" ] && [ "$code" != 000 ]; then result OK "Reaches the activation server" "yes"
    else result STOP "Reaches the activation server" "no" "Loupe cannot be activated without it. A firewall here may block the address or port."; fi
  else result CHECK "Reaches the activation server" "not checked" "Run again with --activation-host and the address we give you."; fi
fi

# --- speed ------------------------------------------------------------------------------------------------------
if [ "$BENCH" = 1 ]; then
  if [ -x "$HERE/models/benchmark.sh" ]; then
    line ""; line "Speed of each model role on the dummy evidence:"
    if "$HERE/models/benchmark.sh" --profile "$PROFILE" --out "$OUT" > "$OUT/benchmark.txt" 2>&1; then
      sed 's/^/       /' "$OUT/benchmark.txt" | tee -a "$REPORT"; result OK "Speed test" "finished"
    else tail -5 "$OUT/benchmark.txt" | sed 's/^/       /' | tee -a "$REPORT"; result STOP "Speed test" "failed" "The whole output is in $OUT/benchmark.txt"; fi
  else result CHECK "Speed test" "not available in this folder" "It runs after the install, when the models are in place."; fi
fi

line ""
if [ "$STOPS" -gt 0 ]; then line "NOT READY. $STOPS to fix first, $CHECKS to look at, $OKS fine."
else line "READY. $CHECKS to look at, $OKS fine."; fi
line "Report: $REPORT"
[ "$STOPS" -eq 0 ]
