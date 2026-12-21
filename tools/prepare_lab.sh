#!/usr/bin/env bash
# Compile and validate locally. Never acquire privileges or start a topology.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
root=/opt/p4-lab
profile="$root/toolchains/p4-2025-jun-01"
if (( EUID == 0 )); then
  echo 'Run prepare_lab.sh as the lab user without sudo.' >&2
  exit 1
fi
if [[ ! -r $profile/env.sh ]]; then
  echo "BLOCKED: missing $profile/env.sh. Complete README section 1.1 first." >&2
  exit 2
fi
# shellcheck disable=SC1091
source "$profile/env.sh"
mkdir -p artifacts
"$PYTHON" -I tools/verify_p4_toolchain.py --root "$root" --output artifacts/toolchain-verification.json
"$PYTHON" -I tools/validate_config.py
"$PYTHON" -I tools/check_p4_source.py
sh tools/compile_p4.sh
bash tools/compile-case2-recovery.sh
bash tools/compile-tc1b.sh
"$PYTHON" -I controller/cli.py validate
"$PYTHON" -I tools/acceptance_v2/cases34.py
"$PYTHON" -I tools/check_environment.py --output artifacts/environment.json --pipeline-json build/load_balancer.json
echo 'PASS: compilation, offline checks and environment audit. No runtime started.'
