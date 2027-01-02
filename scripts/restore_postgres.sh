#!/usr/bin/env bash
set -euo pipefail

input="${1:-}"
target="${RESTORE_DB_NAME:?set RESTORE_DB_NAME}"

if [[ -z "$input" || ! -f "$input" ]]; then
  echo "Usage: RESTORE_DB_NAME=<target> $0 /absolute/path/to/backup.dump" >&2
  exit 2
fi

if [[ "${RESTORE_APPROVED:-false}" != "true" ]]; then
  echo "Set RESTORE_APPROVED=true only for an isolated, approved restore target." >&2
  exit 2
fi

base_args=(
  "--host=${DB_HOST:-127.0.0.1}"
  "--port=${DB_PORT:-5432}"
  "--username=${DB_USER:?set DB_USER}"
)

pg_restore --list "$input" >/dev/null

if psql "${base_args[@]}" --dbname=postgres --tuples-only --no-align \
  --command="SELECT 1 FROM pg_database WHERE datname = '$target'" | grep -q 1; then
  existing_rows="$(
    psql "${base_args[@]}" --dbname="$target" --tuples-only --no-align \
      --command="SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'public'" \
      2>/dev/null || true
  )"
  if [[ "${existing_rows:-0}" != "0" && "${RESTORE_ALLOW_NONEMPTY:-false}" != "true" ]]; then
    echo "Restore target is not empty. Set RESTORE_ALLOW_NONEMPTY=true only if approved." >&2
    exit 2
  fi
else
  createdb "${base_args[@]}" "$target"
fi

pg_restore \
  "${base_args[@]}" \
  --dbname="$target" \
  --no-owner \
  --no-acl \
  --clean \
  --if-exists \
  "$input"

psql "${base_args[@]}" --dbname="$target" --command="SELECT 'restore-ok' AS status;"
