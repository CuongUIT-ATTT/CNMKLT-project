#!/usr/bin/env sh
set -eu

for backend in s1 s2 s3; do
  BACKEND_ID="$backend" "$(dirname "$0")/stop_backend.sh" data || true
  BACKEND_ID="$backend" "$(dirname "$0")/stop_backend.sh" health || true
done
# PID files are removed individually by stop_backend.sh.  Never recursively
# delete an overridable directory from a privileged or Mininet namespace.
