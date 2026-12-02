#!/usr/bin/env bash
# Run Compose with the same data paths and file permissions as this Linux user.
set -eu
cd "$(dirname "$0")"
export PROJECT_PATH="$(pwd -P)"
export APP_UID="$(id -u)" APP_GID="$(id -g)"
DOCKER_GID=$(stat -c %g /var/run/docker.sock)
export DOCKER_GID
mkdir -p .anywikia
if [ "$#" -eq 0 ]; then
    set -- up --build -d
fi
exec docker compose "$@"
