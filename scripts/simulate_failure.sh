#!/usr/bin/env bash
# Usage: simulate_failure.sh [app1|app2] [stop|kill]
#   stop  graceful: SIGTERM, then SIGKILL after 5s (default)
#   kill  abrupt: SIGKILL immediately, like an OOM kill or crash
# Only the two demo containers can be targeted.
source "$(dirname "$0")/_common.sh"
require_docker

service=${1:-app1}
mode=${2:-stop}

case "$service" in
  app1|app2) container="uptimecore-$service" ;;
  *) echo "service must be app1 or app2" >&2; exit 2 ;;
esac

case "$mode" in
  stop) docker stop -t 5 "$container" >/dev/null ;;
  kill) docker kill "$container" >/dev/null ;;
  *) echo "mode must be stop or kill" >&2; exit 2 ;;
esac

echo "$(date '+%H:%M:%S') simulated failure: docker $mode $container"
