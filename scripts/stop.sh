#!/usr/bin/env bash
# Stop and remove the containers and network (the built image is kept).
source "$(dirname "$0")/_common.sh"
require_docker
docker compose down --remove-orphans
