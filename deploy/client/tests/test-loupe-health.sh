#!/usr/bin/env bash
# loupe health against stand-in Docker: every part healthy, models answer; only whisper's start lines differ.
# Speech on Mesa's llvmpipe (a Vulkan device made of processors) or on no card must say NOT READY and exit 1.
set -u
here=$(cd "$(dirname "$0")" && pwd)
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT; fails=0
mkdir -p "$t/bin" "$t/kit"; cp "$here/../../local/loupe" "$t/kit/loupe"
printf '#!/bin/bash\ncase "$*" in\n  *"ps -a --format"*) echo "backend running healthy 0"; echo "migrate exited  0";;\n  *"ps -q backend"*) echo abc;;\n  *" exec "*) echo "  qwen3:32b: installed"; exit ${MODELS:-0};;\n  *"logs --no-log-prefix whisper-rocm"*) cat "$WLOG";;\nesac\n' > "$t/bin/docker"
chmod +x "$t/bin/docker"
head='load_backend: loaded Vulkan backend from /opt/whisper/libggml-vulkan.so
load_backend: loaded CPU backend from /opt/whisper/libggml-cpu-haswell.so
whisper_init_with_params_no_state: use gpu    = 1
whisper_init_with_params_no_state: gpu_device = 0'
card="ggml_vulkan: Found 1 Vulkan devices:
ggml_vulkan: 0 = AMD Radeon AI PRO R9700 (RADV GFX1201) (radv) | uma: 0 | fp16: 1 | warp size: 64 | shared memory: 65536
$head
whisper_backend_init_gpu: device 0: CPU (type: 0)
whisper_backend_init_gpu: device 1: Vulkan0 (type: 1)
whisper_backend_init_gpu: using Vulkan0 backend"
soft="ggml_vulkan: Found 1 Vulkan devices:
ggml_vulkan: 0 = llvmpipe (LLVM 19.1.1, 256 bits) (llvmpipe) | uma: 0 | fp16: 1 | warp size: 8 | shared memory: 32768
$head
whisper_backend_init_gpu: device 0: CPU (type: 0)
whisper_backend_init_gpu: device 1: Vulkan0 (type: 1)
whisper_backend_init_gpu: using Vulkan0 backend"
none="$head
whisper_backend_init_gpu: device 0: CPU (type: 0)
whisper_backend_init_gpu: no GPU found"
run(){ # run <profile> <log text>
  printf 'COMPOSE_PROFILES=%s\nLOUPE_PORT=8080\n' "$1" > "$t/kit/.env"; printf '%s\n' "$2" > "$t/wlog"
  ( export PATH="$t/bin:$PATH" WLOG="$t/wlog"; bash "$t/kit/loupe" health ) > "$t/log" 2>&1; echo $?; }
expect(){ # expect <name> <wanted exit> <got> <text that must appear> [text that must not appear]
  if [ "$2" = "$3" ] && grep -qF -- "$4" "$t/log" && { [ -z "${5:-}" ] || ! grep -qF -- "$5" "$t/log"; }; then echo "ok   $1"
  else echo "FAIL $1 (exit $3, wanted $2; text: $4)"; sed 's/^/     /' "$t/log"; fails=$((fails+1)); fi; }

expect "speech on the card" 0 "$(run rocm "$card")" "speech: on the graphics card (AMD Radeon AI PRO R9700 (RADV GFX1201) (radv))"
expect "speech on llvmpipe is not the card" 1 "$(run rocm "$soft")" "NOT READY  speech: runs on the processors (llvmpipe"
expect "no card found" 1 "$(run rocm "$none")" "NOT READY  speech: whisper found no graphics card"
expect "whisper not started" 1 "$(run rocm "")" "NOT READY  speech: whisper has not started yet"
expect "the last start decides (card, then none)" 1 "$(run rocm "$card
$none")" "whisper found no graphics card"
expect "the last start decides (llvmpipe, then card)" 0 "$(run rocm "$soft
$card")" "speech: on the graphics card (AMD"
expect "cpu profile: speech not checked" 0 "$(run cpu "$none")" "qwen3:32b: installed" "speech:"
expect "a model missing still fails with speech on the card" 1 "$(MODELS=1 run rocm "$card")" "speech: on the graphics card"
[ "$fails" = 0 ] && echo "all passed" || { echo "$fails failed"; exit 1; }
