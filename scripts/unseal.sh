#!/usr/bin/env bash
# Opens a file made by seal.sh into a folder, with either key:
#   RESULTS_KEY=... bash scripts/unseal.sh <sealed file> <folder>
#   OPEN_KEY=<private key file of the run> bash scripts/unseal.sh <sealed file> <folder>     reads <sealed file>.run and .run.key
set -euo pipefail
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
if [ -n "${OPEN_KEY:-}" ]; then
  openssl pkeyutl -decrypt -inkey "$OPEN_KEY" -pkeyopt rsa_padding_mode:oaep -in "$1.run.key" -out "$tmp/once"
  openssl enc -d -aes-256-cbc -pbkdf2 -pass "file:$tmp/once" -in "$1.run" -out "$tmp/pack"
else
  openssl enc -d -aes-256-cbc -pbkdf2 -pass env:RESULTS_KEY -in "$1" -out "$tmp/pack"
fi
mkdir -p "$2"; tar xzf "$tmp/pack" -C "$2"
