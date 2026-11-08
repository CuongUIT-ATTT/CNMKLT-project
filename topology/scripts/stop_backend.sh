#!/usr/bin/env sh
set -eu

ROLE=${1:?usage: stop_backend.sh data|health}
BACKEND_ID=${BACKEND_ID:?BACKEND_ID must identify the backend}
PID_DIR=/tmp/p4-sdn-load-balancer

case "$BACKEND_ID" in s1|s2|s3) ;; *) echo "unknown backend: $BACKEND_ID" >&2; exit 64;; esac
case "$ROLE" in data|health) ;; *) echo "unknown role: $ROLE" >&2; exit 64;; esac

PID_FILE="$PID_DIR/${BACKEND_ID}-${ROLE}.pid"
if [ -f "$PID_FILE" ]; then
  pid=$(cat "$PID_FILE")
  case "$pid" in *[!0-9]*|'') echo "invalid PID file: $PID_FILE" >&2; exit 65;; esac
  if kill -0 "$pid" 2>/dev/null; then
    command=$(tr '\000' ' ' <"/proc/$pid/cmdline" 2>/dev/null || true)
    case "$ROLE" in
      data) expected="services/backend_data/app.py" ;;
      health) expected="services/health_endpoint/app.py" ;;
    esac
    case "$command" in *"$expected"*) ;; *)
      echo "refusing to signal unverified $ROLE process $pid" >&2
      exit 66
      ;;
    esac
    kill "$pid"
    deadline=$(( $(date +%s) + 5 ))
    while kill -0 "$pid" 2>/dev/null && [ "$(date +%s)" -lt "$deadline" ]; do sleep 1; done
    if kill -0 "$pid" 2>/dev/null; then
      echo "verified $ROLE process did not exit: $pid" >&2
      exit 67
    fi
  fi
  rm -f "$PID_FILE"
fi
