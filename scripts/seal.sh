#!/usr/bin/env bash
# Packs the files named into one encrypted file (AES-256, key = secret RESULTS_KEY), so run details never sit in a public
# artifact. Missing files are skipped. Open it with: openssl enc -d -aes-256-cbc -pbkdf2 -pass env:RESULTS_KEY -in F | tar xz
#   bash scripts/seal.sh <out file> <file or folder> ...
set -euo pipefail
out="$1"; shift
[ -n "${RESULTS_KEY:-}" ] || { echo "RESULTS_KEY is not set: nothing sealed"; exit 1; }
have=(); for f in "$@"; do [ -e "$f" ] && have+=("$f"); done
tar czf - "${have[@]}" | openssl enc -aes-256-cbc -pbkdf2 -salt -pass env:RESULTS_KEY -out "$out"
echo "sealed ${#have[@]} item(s) into $out"
