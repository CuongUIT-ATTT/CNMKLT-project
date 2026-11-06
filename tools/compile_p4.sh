#!/usr/bin/env sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
P4C=${P4C:-p4c-bm2-ss}
BUILD="$ROOT/build"
SOURCE="$ROOT/p4src/load_balancer.p4"
P4INFO="$BUILD/load_balancer.p4info.txt"
JSON="$BUILD/load_balancer.json"

if ! command -v "$P4C" >/dev/null 2>&1; then
  printf '%s\n' "BLOCKED: $P4C is not installed" >&2
  exit 2
fi
mkdir -p "$BUILD"
"$P4C" --p4v 16 --p4runtime-files "$P4INFO" -o "$JSON" "$SOURCE"
python3 -I "$ROOT/tools/write_pipeline_manifest.py" \
  --p4info "$P4INFO" --json "$JSON" --contract "$ROOT/config/pipeline_contract.yaml" \
  --output "$BUILD/pipeline-manifest.json"
python3 -I "$ROOT/tools/check_p4info_contract.py" "$P4INFO"
printf '%s\n' "PASS: compiled P4 artifacts and validated P4Info contract in $BUILD"
