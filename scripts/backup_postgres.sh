#!/usr/bin/env bash
set -euo pipefail

output="${1:-}"
database="${DB_NAME:?set DB_NAME}"

if [[ -z "$output" ]]; then
  echo "Usage: $0 /absolute/path/to/backup.dump" >&2
  exit 2
fi

mkdir -p "$(dirname "$output")"
pg_dump \
  --host="${DB_HOST:-127.0.0.1}" \
  --port="${DB_PORT:-5432}" \
  --username="${DB_USER:?set DB_USER}" \
  --format=custom \
  --no-owner \
  --no-acl \
  --file="$output" \
  "$database"

pg_restore --list "$output" >/dev/null
echo "Backup created and validated: $output"
