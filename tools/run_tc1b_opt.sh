#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

: "${OPT_PREFIX:=/opt/p4-lab/toolchains/bmv2-opt}"
: "${PREFLIGHT:=artifacts/tc1b-opt-preflight.json}"
: "${ARTIFACT_DIR:=artifacts/tc1b-opt-runtime}"

if [[ -z "${PYTHON:-}" ]]; then
  if [[ -x /opt/p4-lab/toolchains/p4-2025-jun-01/venv/bin/python ]]; then
    PYTHON=/opt/p4-lab/toolchains/p4-2025-jun-01/venv/bin/python
  else
    PYTHON=python3
  fi
fi
if [[ "$PYTHON" == */* && ! -x "$PYTHON" ]]; then
  echo "BLOCKED: selected Python interpreter is missing or not executable: $PYTHON" >&2
  exit 2
fi

case "$OPT_PREFIX" in
  /*) ;;
  *)
    echo "BLOCKED: OPT_PREFIX must be an absolute BMv2 toolchain directory" >&2
    exit 2
    ;;
esac

BMV2_BINARY="$OPT_PREFIX/bin/simple_switch_grpc"
BMV2_LIBRARY_DIR="$OPT_PREFIX/lib"
if [[ ! -x "$BMV2_BINARY" ]]; then
  echo "BLOCKED: optimized BMv2 binary is missing or not executable: $BMV2_BINARY" >&2
  exit 2
fi
if [[ ! -d "$BMV2_LIBRARY_DIR" ]]; then
  echo "BLOCKED: optimized BMv2 library directory is missing: $BMV2_LIBRARY_DIR" >&2
  exit 2
fi

PATH_VALUE="$OPT_PREFIX/bin${PATH:+:$PATH}"
LD_LIBRARY_PATH_VALUE="$BMV2_LIBRARY_DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
COMMON_ARGS=(
  --bmv2-prefix "$OPT_PREFIX"
  --preflight "$PREFLIGHT"
  --artifact-dir "$ARTIFACT_DIR"
)

sudo -v

sudo env \
  "PATH=$PATH_VALUE" \
  "LD_LIBRARY_PATH=$LD_LIBRARY_PATH_VALUE" \
  "$PYTHON" -I tools/run_tc1b_runtime_acceptance.py \
  "${COMMON_ARGS[@]}" \
  --preflight-only

sudo env \
  "PATH=$PATH_VALUE" \
  "LD_LIBRARY_PATH=$LD_LIBRARY_PATH_VALUE" \
  "$PYTHON" -I tools/run_tc1b_runtime_acceptance.py \
  "${COMMON_ARGS[@]}" \
  --operator-approved-runtime
