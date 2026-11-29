#!/usr/bin/env bash
# End-to-end failure/recovery demonstration against real containers.
#
#   1. start app1, app2 and Nginx       5. traffic keeps flowing via app2
#   2. start UptimeCore (headless)      6. UptimeCore restarts app1
#   3. start steady traffic via Nginx   7. both instances healthy again
#   4. stop app1                        8. print measured timings and success rate
#
# Usage: demo.sh [failure_mode]   failure_mode = stop (default) | kill
source "$(dirname "$0")/_common.sh"
require_docker

MODE=${1:-stop}
OUT=docs/demo-results
mkdir -p "$OUT" logs
INCIDENTS=logs/demo-incidents.jsonl
TRAFFIC_SECONDS=60
FAIL_AFTER=12
rm -f "$INCIDENTS"

MON_PID=""; TRAFFIC_PID=""
cleanup() {
  [[ -n "$TRAFFIC_PID" ]] && kill "$TRAFFIC_PID" 2>/dev/null || true
  [[ -n "$MON_PID" ]] && kill "$MON_PID" 2>/dev/null && wait "$MON_PID" 2>/dev/null || true
}
trap cleanup EXIT

step() { printf '\n\033[1;36m[%s] %s\033[0m\n' "$(date '+%H:%M:%S')" "$*"; }

step "1. Starting infrastructure"
./scripts/start.sh

step "2. Starting UptimeCore monitor (headless, events below)"
"$PY" -m uptimecore --headless --incident-log "$INCIDENTS" &
MON_PID=$!
sleep 6

step "Both instances healthy; Nginx distribution over 10 requests:"
for _ in $(seq 10); do curl -sS --max-time 5 http://127.0.0.1:8080/ | sed -E 's/.*"instance": ?"([^"]+)".*/\1/'; done | sort | uniq -c

step "3. Sending ${TRAFFIC_SECONDS}s of traffic through Nginx (~10 req/s)"
"$PY" scripts/traffic.py --duration "$TRAFFIC_SECONDS" --rate 10 --json "$OUT/traffic.json" > logs/demo-traffic.log 2>&1 &
TRAFFIC_PID=$!
sleep "$FAIL_AFTER"

step "4. Injecting failure: docker $MODE uptimecore-app1"
now() { "$PY" -c 'import time; print(time.time())'; }
INJECTED_AT=$(now)
./scripts/simulate_failure.sh app1 "$MODE"   # returns once the container has exited
STOPPED_AT=$(now)

step "5/6. Waiting for UptimeCore to detect and recover app1..."
deadline=$((SECONDS + 120))
until [[ -s "$INCIDENTS" ]]; do
  if (( SECONDS >= deadline )); then echo "no incident recorded within 120s" >&2; exit 1; fi
  sleep 1
done
docker compose ps --all --format 'table {{.Name}}\t{{.State}}\t{{.Status}}'

step "Waiting for the traffic run to finish..."
wait "$TRAFFIC_PID"; TRAFFIC_PID=""
grep FAILED logs/demo-traffic.log || echo "  (no failed client requests)"

step "7. Both instances healthy again; Nginx distribution over 10 requests:"
for _ in $(seq 10); do curl -sS --max-time 5 http://127.0.0.1:8080/ | sed -E 's/.*"instance": ?"([^"]+)".*/\1/'; done | sort | uniq -c

kill "$MON_PID"; wait "$MON_PID" 2>/dev/null || true; MON_PID=""

step "8. Measured results (also saved to $OUT/latest.md)"
"$PY" scripts/demo_report.py "$MODE" "$INJECTED_AT" "$STOPPED_AT" "$INCIDENTS" "$OUT/traffic.json" "$OUT/latest.md"
cp "$OUT/latest.md" "$OUT/run-$(date '+%Y%m%d-%H%M%S')-$MODE.md"
cat "$INCIDENTS" >> logs/incidents.jsonl   # keep demo incidents in the main history

echo
echo "Stack is still running. Stop it with: ./scripts/stop.sh"
