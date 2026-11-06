#!/usr/bin/env sh
set -eu

for backend in s1 s2 s3; do
  BACKEND_ID="$backend" "$(dirname "$0")/stop_backend.sh" data || true
  BACKEND_ID="$backend" "$(dirname "$0")/stop_backend.sh" health || true
done
rm -rf "${PID_DIR:-/tmp/p4-sdn-load-balancer}"
