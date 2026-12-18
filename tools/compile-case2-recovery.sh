#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${P4C:=p4c-bm2-ss}"
: "${PYTHON:=python3}"
mkdir -p build
"$P4C" --p4v 16 --p4runtime-files build/case2-recovery.p4info.txt -o build/case2-recovery.json p4src/load_balancer_case2.p4
"$PYTHON" - <<'PY'
from pathlib import Path
from controller.p4info import P4InfoResolver
from hashlib import sha256
import json
base = Path("build")
p4info, data = base/"case2-recovery.p4info.txt", base/"case2-recovery.json"
resolver = P4InfoResolver.from_file(p4info, recovery_pins=True)
expected = ["bucket_to_server", "reverse_nat", "backend_ips", "ipv4_forward_tbl", "flow_pin"]
assert set(resolver.table_names()) == {"MyIngress." + name for name in expected}
manifest = {"contract": {"expected_tables": expected, "variant": "controlled-case2-exact-flow-pins"},
            "p4info_sha256": sha256(p4info.read_bytes()).hexdigest(),
            "bmv2_json_sha256": sha256(data.read_bytes()).hexdigest()}
(base/"case2-recovery.manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
print("Case 2 variant: compiler output, five-table schema and artifact hashes verified")
PY
