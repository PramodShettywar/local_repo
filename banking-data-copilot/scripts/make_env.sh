#!/usr/bin/env bash
# Create .env from the example with random passwords and a signing key. Never overwrites an existing file.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -e .env ] && { echo ".env already exists; nothing changed."; exit 1; }
umask 077
while IFS= read -r line; do
  case "$line" in
    POSTGRES_PASSWORD=|READONLY_DB_PASSWORD=|SECRET_KEY=) echo "$line$(od -An -tx1 -N24 /dev/urandom | tr -d ' \n')" ;;
    *) echo "$line" ;;
  esac
done < .env.example > .env
echo "Created .env"
