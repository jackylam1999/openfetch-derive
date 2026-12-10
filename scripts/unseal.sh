#!/usr/bin/env bash
# Opens a file made by seal.sh into a folder.   bash scripts/unseal.sh <sealed file> <folder>
set -euo pipefail
mkdir -p "$2"; openssl enc -d -aes-256-cbc -pbkdf2 -pass env:RESULTS_KEY -in "$1" | tar xzf - -C "$2"
