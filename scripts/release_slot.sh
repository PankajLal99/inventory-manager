#!/usr/bin/env bash
set -euo pipefail

slot="${1:-}"
compose_file="${COMPOSE_FILE:-compose.multitenant.yml}"

case "$slot" in
  blue|green) ;;
  *)
    echo "Usage: $0 blue|green" >&2
    exit 2
    ;;
esac

export BACKEND_UPSTREAM="backend-${slot}:8000"
export FRONTEND_UPSTREAM="frontend-${slot}:80"

previous_backend=""
previous_frontend=""
edge_id="$(docker compose -f "$compose_file" ps -q edge || true)"
if [[ -n "$edge_id" ]]; then
  previous_backend="$(docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$edge_id" | sed -n 's/^BACKEND_UPSTREAM=//p' | head -1)"
  previous_frontend="$(docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$edge_id" | sed -n 's/^FRONTEND_UPSTREAM=//p' | head -1)"
fi

docker compose -f "$compose_file" --profile ops run --rm migrate
docker compose -f "$compose_file" --profile "$slot" up -d \
  "backend-${slot}" "frontend-${slot}"

for attempt in $(seq 1 30); do
  if docker compose -f "$compose_file" exec -T "backend-${slot}" \
    python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/', timeout=5)" \
    >/dev/null 2>&1; then
    break
  fi
  if [[ "$attempt" -eq 30 ]]; then
    echo "Release slot ${slot} did not become healthy; traffic was not switched" >&2
    exit 1
  fi
  sleep 2
done

docker compose -f "$compose_file" up -d --force-recreate edge
if curl --fail --silent --show-error "http://127.0.0.1:${EDGE_PORT:-8080}/health/" >/dev/null; then
  printf '%s\n' "$slot" > deploy/.active-slot
  echo "Release slot switched to ${slot}"
  exit 0
fi

if [[ -n "$previous_backend" && -n "$previous_frontend" ]]; then
  export BACKEND_UPSTREAM="$previous_backend"
  export FRONTEND_UPSTREAM="$previous_frontend"
  docker compose -f "$compose_file" up -d --force-recreate edge
fi

echo "Edge health failed after switching; previous slot was restored when available" >&2
exit 1
