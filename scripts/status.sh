#!/usr/bin/env bash
# Show container state, direct health of each instance, and Nginx distribution.
source "$(dirname "$0")/_common.sh"
require_docker

echo "== Containers"
docker compose ps --all --format 'table {{.Name}}\t{{.State}}\t{{.Status}}\t{{.Ports}}'

echo
echo "== Direct health checks"
for svc in app1:5001 app2:5002; do
  name=${svc%%:*}; port=${svc##*:}
  if out=$(curl -fsS --max-time 2 -w ' (%{time_total}s)' "http://127.0.0.1:$port/health" 2>&1 | tr -d '\n'); then
    echo "  $name  UP    $out"
  else
    echo "  $name  DOWN  $out"
  fi
done

echo
echo "== 10 requests through Nginx (127.0.0.1:8080)"
for _ in $(seq 10); do
  curl -sS --max-time 5 http://127.0.0.1:8080/ | sed -E 's/.*"instance": ?"([^"]+)".*/\1/' || echo "request failed"
done | sort | uniq -c

if [[ -f logs/incidents.jsonl ]]; then
  echo
  echo "== Last 3 incidents (logs/incidents.jsonl)"
  tail -n 3 logs/incidents.jsonl
fi
