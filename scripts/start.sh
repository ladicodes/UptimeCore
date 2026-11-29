#!/usr/bin/env bash
# Build and start app1, app2 and Nginx, then wait until all three answer.
source "$(dirname "$0")/_common.sh"
require_docker

docker compose up -d --build
echo "Waiting for services..."
wait_healthy http://127.0.0.1:5001/health
wait_healthy http://127.0.0.1:5002/health
wait_healthy http://127.0.0.1:8080/nginx-health
echo "All services up:"
echo "  load balancer  http://127.0.0.1:8080/"
echo "  app1 (direct)  http://127.0.0.1:5001/health"
echo "  app2 (direct)  http://127.0.0.1:5002/health"
echo "Run the monitor with:  $PY -m uptimecore"
