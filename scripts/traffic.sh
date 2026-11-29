#!/usr/bin/env bash
# Usage: traffic.sh [duration_seconds] [requests_per_second]
# Sends GET requests through Nginx and reports the measured success rate.
source "$(dirname "$0")/_common.sh"
exec "$PY" scripts/traffic.py --duration "${1:-20}" --rate "${2:-10}"
