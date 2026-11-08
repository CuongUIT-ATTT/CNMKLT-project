#!/usr/bin/env sh
set -eu

ROLE=${1:?usage: start_backend.sh data|health}
BACKEND_ID=${BACKEND_ID:?BACKEND_ID must identify the backend}
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
PID_DIR=/tmp/p4-sdn-load-balancer
mkdir -p "$PID_DIR"

case "$BACKEND_ID" in s1|s2|s3) ;; *) echo "unknown backend: $BACKEND_ID" >&2; exit 64;; esac
case "$ROLE" in
  data)
    nohup python3 -I "$ROOT/services/backend_data/app.py" --host 0.0.0.0 --port 8080 --backend-id "$BACKEND_ID" >"$PID_DIR/${BACKEND_ID}-data.log" 2>&1 &
    echo $! >"$PID_DIR/${BACKEND_ID}-data.pid"
    ;;
  health)
    nohup python3 -I "$ROOT/services/health_endpoint/app.py" --host 0.0.0.0 --port 80 >"$PID_DIR/${BACKEND_ID}-health.log" 2>&1 &
    echo $! >"$PID_DIR/${BACKEND_ID}-health.pid"
    ;;
  *)
    echo "unknown role: $ROLE" >&2
    exit 64
    ;;
esac
