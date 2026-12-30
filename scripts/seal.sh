#!/usr/bin/env bash
# Packs the files named into one encrypted file (AES-256, key = secret RESULTS_KEY), so nothing a run makes sits open in a public
# artifact. Missing files are skipped; nothing at all to pack is an error. Open it with scripts/unseal.sh.
# With OPEN_WITH set (a public key, base64: safe to show) it also writes <out file>.run and <out file>.run.key: the same files,
# which only the holder of the matching private key can open. So whoever started the run opens it without RESULTS_KEY.
#   bash scripts/seal.sh <out file> <file or folder> ...
#   bash scripts/seal.sh --check          both keys are usable (run it first, so a bad key stops a run before the work, not after)
set -euo pipefail
[ -n "${RESULTS_KEY:-}" ] || { echo "RESULTS_KEY is not set: nothing sealed"; exit 1; }
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
if [ -n "${OPEN_WITH:-}" ]; then
  printf %s "$OPEN_WITH" | base64 -d > "$tmp/pub.pem" 2>/dev/null && openssl pkey -pubin -in "$tmp/pub.pem" -noout 2>/dev/null \
    || { echo "open_with is not a public key: nothing sealed"; exit 1; }
fi
[ "${1:-}" != "--check" ] || { echo "keys are usable"; exit 0; }
out="$1"; shift
have=(); for f in "$@"; do [ -e "$f" ] && have+=("$f"); done
[ "${#have[@]}" -gt 0 ] || { echo "nothing to seal into $out"; exit 1; }
tar czf "$tmp/pack" "${have[@]}"
openssl enc -aes-256-cbc -pbkdf2 -salt -pass env:RESULTS_KEY -in "$tmp/pack" -out "$out"
if [ -n "${OPEN_WITH:-}" ]; then
  openssl rand -hex 32 > "$tmp/once"
  openssl enc -aes-256-cbc -pbkdf2 -salt -pass "file:$tmp/once" -in "$tmp/pack" -out "$out.run"
  openssl pkeyutl -encrypt -pubin -inkey "$tmp/pub.pem" -pkeyopt rsa_padding_mode:oaep -in "$tmp/once" -out "$out.run.key"
fi
echo "sealed ${#have[@]} item(s) into $out"
