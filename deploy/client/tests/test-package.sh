#!/usr/bin/env bash
# Tests build-package.sh and the first steps of install.sh. Needs root and Docker. Makes and removes one tiny image.
set -u
here=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d "${TMPDIR:-/tmp}/package.XXXXXX"); fails=0; IMG="package-test-$$:1"
trap 'docker rmi -f "$IMG" >/dev/null 2>&1; rm -rf "$T"' EXIT
ok(){ if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: got '$2', expected '$3'"; sed 's/^/     /' "$T/log" | tail -5; fails=$((fails + 1)); fi; }
export LOUPE_PACKAGE_KEY="$T/key/package.key" LOUPE_INSTALL_LOG="$T/install.log"
build(){ bash "$here/build-package.sh" --contents "$T/contents" --out "$T/kit" --tag 1 > "$T/log" 2>&1; echo $?; }
run(){ bash "$T/kit/install.sh" --data "$T/data" "$@" > "$T/log" 2>&1; echo $?; }
mkdir -p "$T/rootfs/etc" "$T/extra"; echo hello > "$T/rootfs/etc/hello"; echo one > "$T/extra/one"
tar -C "$T/rootfs" -c . | docker import -c 'ENV A=1' - "$IMG" >/dev/null
printf '# a comment\nimage\t%s\ncopy\t%s\textra\n' "$IMG" "$T/extra" > "$T/contents"
ok "a package is made" "$(build)" 0
ok "the key is readable by root only" "$(stat -c %a "$T/key/package.key")" 600
ok "the key is not in the package" "$(grep -rl 'PRIVATE KEY' "$T/kit" | wc -l)" 0
ok "the files check passes" "$(run --only files)" 0
docker rmi -f "$IMG" >/dev/null
ok "the image file is in the package" "$(ls "$T/kit/images/" | grep -c "tar$")" 1
ok "a missing image is loaded" "$(run --only images)" 0
ok "it says so" "$(grep -c 'Loading 1 of 1' "$T/log")" 1
ok "a second run" "$(run --only images)" 0
ok "loads nothing" "$(grep -c '0 loaded now' "$T/log")" 1
ok "the image holds what we made" "$(docker create --name "pt$$" "$IMG" x >/dev/null; docker cp "pt$$:/etc/hello" - | tar -xO; docker rm "pt$$" >/dev/null)" hello
(cd "$T/kit" && HOME="$T" bash ./preflight.sh --profile cpu --offline --data "$T/data" > "$T/log" 2>&1); rm -rf "$(sed -n 's/^ *Report: //p' "$T/log" | xargs -r dirname)"
ok "the readiness check leaves nothing in the install folder" "$(run --only files)" 0
echo two > "$T/kit/extra/one"; ok "a changed file stops it" "$(run --only files)" 1
echo one > "$T/kit/extra/one"; echo x > "$T/kit/extra/planted"; ok "a file we did not make stops it" "$(run --only files)" 1
ok "and is named" "$(grep -c 'extra/planted' "$T/log")" 1
rm "$T/kit/extra/planted"; ok "put right, it passes" "$(run --only files)" 0
echo "$(sha256sum /dev/null | cut -d' ' -f1)  nothing" >> "$T/kit/MANIFEST.sha256"; ok "a changed list stops it" "$(run --only files)" 1
ok "and says it was not signed by us" "$(grep -c 'not signed by us' "$T/log")" 1
printf -- '-----BEGIN %s KEY-----\n' PRIVATE > "$T/extra/oops"; ok "a package with a key in it is refused" "$(build)" 1
printf 'image\t%s\tpackage-test-other:@TAG@\n' "$IMG" > "$T/contents"; rm -rf "$T/kit"
ok "an image travels under the name Loupe asks for" "$(build) $(cut -f2 "$T/kit/images/images.tsv")" "0 package-test-other:1"
docker rmi -f package-test-other:1 >/dev/null 2>&1
# The log goes to us when something fails, so the one-time password is never in it.
(LOG="$T/pw.log"; exec > >(tee >(sed -uE "$(sed -nE "s/^exec > >\(tee >\(sed -uE '([^']+)'.*/\1/p" "$here/install.sh")" >> "$LOG")) 2>&1
  echo "  Password: abcde-12345"; echo "other line"; sleep 1) > "$T/log"
ok "the password is on the screen and not in the log" "$(grep -c abcde "$T/log") $(grep -c abcde "$T/pw.log") $(grep -c 'other line' "$T/pw.log")" "1 0 1"
[ "$fails" = 0 ] && echo "All passed." || { echo "$fails failed."; exit 1; }
