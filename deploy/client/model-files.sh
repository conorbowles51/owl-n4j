# Reading a folder of Ollama models without starting Ollama. Used by preflight.sh and install.sh.
model_file(){ echo "$1/manifests/registry.ollama.ai/library/${2%%:*}/${2##*:}"; }   # <store> <name:tag>

# The digest the model library publishes, which is also what "ollama list" shows. Up to Ollama 0.3x it is the SHA-256 of
# the manifest on disk. Later versions keep the library's manifest as one more part and write their own around it.
model_digest(){ # <store> <name:tag>
  local f pulled blob part; f=$(model_file "$1" "$2")
  pulled=$(grep -oE '"mediaType":"application/vnd.docker.distribution.manifest.v2\+json","digest":"sha256:[0-9a-f]{64}"' "$f" | grep -oE '[0-9a-f]{64}' | head -1)
  blob="$1/blobs/sha256-$pulled"
  if [ -n "$pulled" ] && [ "$(sha256sum "$blob" 2>/dev/null | cut -d' ' -f1)" = "$pulled" ]; then
    for part in $(grep -oE 'sha256:[0-9a-f]{64}' "$blob"); do   # what is used must be what the library lists
      grep -q "$part" "$f" || { sha256sum "$f" | cut -d' ' -f1; return; }
    done
    echo "$pulled"
  else sha256sum "$f" | cut -d' ' -f1; fi
}

# True when every part the manifest names is on disk at its full size: a pull that stopped leaves one short.
model_complete(){ # <store> <name:tag>
  local part size
  while read -r part size; do
    [ "$(stat -c %s "$1/blobs/sha256-$part" 2>/dev/null)" = "$size" ] || return 1
  done < <(grep -oE '"digest":"sha256:[0-9a-f]{64}","size":[0-9]+' "$(model_file "$1" "$2")" | sed -E 's/"digest":"sha256:([0-9a-f]+)","size":([0-9]+)/\1 \2/')
}
