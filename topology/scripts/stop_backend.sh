#!/usr/bin/env sh
set -eu

ROLE=${1:?usage: stop_backend.sh data|health}
BACKEND_ID=${BACKEND_ID:?BACKEND_ID must identify the backend}
PID_DIR=${PID_DIR:-/tmp/p4-sdn-load-balancer}
PID_FILE="$PID_DIR/${BACKEND_ID}-${ROLE}.pid"

if [ -f "$PID_FILE" ]; then
  pid=$(cat "$PID_FILE")
  if kill -0 "$pid" 2>/dev/null; then
    kill "$pid"
  fi
  rm -f "$PID_FILE"
fi
