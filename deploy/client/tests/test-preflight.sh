#!/usr/bin/env bash
# preflight.sh against an invented machine: the kernel's lists and every outside command are stand-ins.
set -u
here=$(cd "$(dirname "$0")" && pwd); script=$here/../preflight.sh
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT; fails=0
mkdir -p "$t/bin" "$t/proc" "$t/dev/dri" "$t/sys/module/amdgpu" "$t/data" "$t/docker"
touch "$t/dev/kfd" "$t/dev/dri/renderD128"; echo 6.16.13 > "$t/sys/module/amdgpu/version"
card(){ mkdir -p "$t/sys/bus/pci/devices/$1"; echo 0x1002 > "$t/sys/bus/pci/devices/$1/vendor"
  echo "$2" > "$t/sys/bus/pci/devices/$1/class"; echo "$3" > "$t/sys/bus/pci/devices/$1/mem_info_vram_total"; }
card c1 0x030000 34208743424; card c2 0x030000 34208743424; card igpu 0x030000 536870912; card sound 0x040300 0
printf 'ID=ubuntu\nVERSION_ID="24.04"\nPRETTY_NAME="Ubuntu 24.04.4 LTS"\n' > "$t/os"
echo 'MemTotal:       131072000 kB' > "$t/proc/meminfo"
stub(){ printf '#!/bin/bash\n%s\n' "$2" > "$t/bin/$1"; chmod +x "$t/bin/$1"; }
stub uname 'case $1 in -r) echo ${K:-6.17.0-20-generic};; *) echo x86_64;; esac'
stub nproc 'echo 48'
stub rocminfo 'for i in $(seq ${N:-2}); do echo "  Name:                    gfx1201"; echo "    Name:  amdgcn-amd-amdhsa--gfx1201"; done'
stub docker 'case "$*" in "info"*) echo "29.1.4|$DROOT";; *short*) echo 5.0.1;; esac; echo "docker $*" >> $CALLS'
stub df 'printf "h\n/dev/x 1 1 ${FREE:-9000} 1%% /\n"'
stub ss 'true'
stub curl 'printf "${CODE:-200}"'
stub gsettings 'echo ${AUTOMOUNT:-false}'
stub timedatectl 'echo yes'
stub mokutil 'echo SecureBoot disabled'
stub lsblk 'echo "NAME=\"sdb\" SIZE=\"2T\" ROTA=\"1\" TRAN=\"\" RO=\"0\""'
stub ollama 'echo ollama version is 0.40.22'
stub systemctl 'exit 1'
# A model folder holding every model, made from stand-in manifests, with a list of their digests beside a copy of the script.
mkdir -p "$t/kit" "$t/store/blobs"; cp "$script" "$here/../model-files.sh" "$t/kit/"; script=$t/kit/preflight.sh; export PREFLIGHT_STORES=$t/store
printf 'weights' > "$t/store/blobs/sha256-$(printf '%064d' 1)"
for m in qwen3:32b:yes:20.2 llama3.3:70b:optional:42.5; do IFS=: read -r n tag need gb <<< "$m"
  f=$t/store/manifests/registry.ollama.ai/library/$n/$tag; mkdir -p "$(dirname "$f")"
  printf '{"layers":[{"digest":"sha256:%064d","size":7}],"n":"%s"}' 1 "$n" > "$f"
  printf '%s:%s\t%s\t%s\t%s\n' "$n" "$tag" "$(sha256sum "$f" | cut -d' ' -f1)" "$need" "$gb" >> "$t/kit/models.rocm.lock"; done
export CALLS=$t/calls DROOT=$t/docker; : > "$CALLS"
run(){ ( export PATH="$t/bin:$PATH" PREFLIGHT_PROC=$t/proc PREFLIGHT_SYS=$t/sys PREFLIGHT_OS_RELEASE=${OS:-$t/os} PREFLIGHT_DEV=$t/dev
  bash "$script" --data "$t/data" --out "$t/out" "$@" ) > "$t/log" 2>&1; echo $?; }
expect(){ # expect <name> <wanted exit> <got> [text that must appear]
  if [ "$2" = "$3" ] && { [ -z "${4:-}" ] || grep -qF -- "$4" "$t/log"; }; then echo "ok   $1"
  else echo "FAIL $1 (exit $3, wanted $2; text: ${4:-})"; sed 's/^/     /' "$t/log"; fails=$((fails+1)); fi; }

got=$(run --evidence-gb 4000 --activation-host 192.0.2.1); expect "a ready machine" 0 "$got" "READY."
expect "a model is checked by its digest" 0 "$got" "Model qwen3:32b: complete, the version we tested"
expect "two large cards, the small one set apart" 0 "$got" "2, and 1 smaller one that is not used"
expect "ROCm counts the cards, not their code objects" 0 "$got" "sees 2 R9700-class cards"
expect "a drive with no known connection keeps its other columns" 0 "$got" "sdb  2T  hard disk    writable"
grep -vE '^docker (info|compose version)' "$CALLS" && { echo "FAIL docker was asked to do more than report"; fails=$((fails+1)); } || echo "ok   docker is only asked to report"
got=$(N=1 run); expect "one card missing from ROCm stops it" 1 "$got" "sees 1 of 2"
m=$t/store/manifests/registry.ollama.ai/library
got=$(PREFLIGHT_STORES=$t/none run); expect "models not here are counted in the space" 0 "$got" "9000 GB free, 224 GB planned"
got=$(PREFLIGHT_STORES=$t/none FREE=200 run); expect "too little space without the large model warns" 0 "$got" "200 GB free, 224 GB planned"
printf 'wei' > "$t/store/blobs/sha256-$(printf '%064d' 1)"
got=$(run); expect "a model pulled in part is named" 0 "$got" "Model qwen3:32b: part of it is missing"
printf 'weights' > "$t/store/blobs/sha256-$(printf '%064d' 1)"; printf ' ' >> "$m/qwen3/32b"
got=$(run); expect "another version of a model is named" 0 "$got" "Model qwen3:32b: another version"
# Ollama from 0.40 on keeps the library's manifest as one more part, and its own file around it has another hash.
published='{"layers":[{"digest":"sha256:'$(printf '%064d' 1)'","size":7}],"n":"qwen3"}'; sum=$(printf '%s' "$published" | sha256sum | cut -d' ' -f1)
printf '%s' "$published" > "$t/store/blobs/sha256-$sum"
around(){ printf '{"layers":[{"digest":"sha256:%064d","size":7},{"mediaType":"application/vnd.docker.distribution.manifest.v2+json","digest":"sha256:%s","size":%s}]}' "$1" "$sum" "${#published}" > "$m/qwen3/32b"; }
around 1; got=$(run); expect "a model pulled by a newer Ollama is the same version" 0 "$got" "Model qwen3:32b: complete, the version we tested"
printf 'WEIGHTS' > "$t/store/blobs/sha256-$(printf '%064d' 2)"
around 2; got=$(run); expect "other weights under the library's name are another version" 0 "$got" "Model qwen3:32b: another version"
got=$(FREE=100 run); expect "too little space stops it" 1 "$got" "STOP   Space"
got=$(FREE=9000 run --evidence-gb 8000); expect "the drive copies are counted" 1 "$got" "16160 GB planned"
got=$(K=5.15.0-1 run); expect "an old kernel stops it" 1 "$got" "Too old"
got=$(AUTOMOUNT=true run); expect "automatic mounting is called out" 0 "$got" "Plug in no evidence drive"
got=$(CODE=000 run --activation-host 192.0.2.1); expect "no activation server stops it" 1 "$got" "cannot be activated"
printf 'ID=debian\nVERSION_ID="13"\nPRETTY_NAME="Debian 13"\n' > "$t/os2"
got=$(OS=$t/os2 run); expect "another Linux stops it" 1 "$got" "Ubuntu 24.04 only"
got=$(run --evidence-gb lots); expect "a wrong number is refused" 2 "$got"
got=$(run --data); expect "a missing value is refused" 2 "$got"
awk -F'\t' 'NF!=4{bad=1} END{exit bad}' "$t/out/results.tsv" && echo "ok   results.tsv has four columns" || { echo "FAIL results.tsv"; fails=$((fails+1)); }
[ $fails = 0 ] && echo "all passed" || { echo "$fails failed"; exit 1; }
