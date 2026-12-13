#!/bin/sh
# Create .env from .env.example, replacing every "change-me" with a random secret.
set -eu
cd "$(dirname "$0")/.."
if [ -f .env ]; then echo ".env already exists; not overwriting." >&2; exit 1; fi
rand() { head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'; }
while IFS= read -r line || [ -n "$line" ]; do
  case "$line" in
    *=change-me) printf '%s=%s\n' "${line%%=*}" "$(rand)" ;;
    *) printf '%s\n' "$line" ;;
  esac
done < .env.example > .env
echo "Created .env with random secrets. First administrator: user admin, password in HUB_PASSWORD."
