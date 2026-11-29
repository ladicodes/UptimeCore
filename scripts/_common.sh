# Sourced by the other scripts.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ -x .venv/bin/python ]]; then PY=.venv/bin/python; else PY=python3; fi

require_docker() {
  if ! command -v docker >/dev/null 2>&1; then
    echo "ERROR: docker CLI not found. Install Docker Desktop (macOS) or Docker Engine + Compose v2 (Linux)." >&2
    exit 1
  fi
  if ! docker info >/dev/null 2>&1; then
    echo "ERROR: Docker daemon is not reachable. Is Docker running?" >&2
    exit 1
  fi
}

# wait_healthy URL [seconds]
wait_healthy() {
  local url=$1 deadline=$((SECONDS + ${2:-60}))
  until curl -fsS --max-time 2 "$url" >/dev/null 2>&1; do
    if (( SECONDS >= deadline )); then echo "timed out waiting for $url" >&2; return 1; fi
    sleep 1
  done
}
