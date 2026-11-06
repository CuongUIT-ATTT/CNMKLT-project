#!/usr/bin/env python3
"""Static checks only; this intentionally is not a P4Info contract check."""
from __future__ import annotations

from pathlib import Path
import re
import sys

SOURCE = Path(__file__).resolve().parents[1] / "p4src" / "load_balancer.p4"
REQUIRED = {
    "VIP": "0x0A000064",
    "VIP_PORT": "80",
    "BACKEND_DATA_PORT": "8080",
    "NUM_BUCKETS": "192",
}
TABLES = ("bucket_to_server", "reverse_nat", "backend_ips", "ipv4_forward_tbl")


def main() -> int:
    if not SOURCE.exists():
        print(f"FAIL: missing {SOURCE}", file=sys.stderr)
        return 1
    source = SOURCE.read_text(encoding="utf-8")
    errors: list[str] = []
    for name, value in REQUIRED.items():
        if not re.search(rf"const\s+bit<\d+>\s+{name}\s*=\s*[^;]*{re.escape(value)}", source):
            errors.append(f"missing expected compile-time constant {name}={value}")
    for table in TABLES:
        if not re.search(rf"\btable\s+{table}\s*{{", source):
            errors.append(f"missing table {table}")
    for forbidden in ("backend_sources", "via_vip"):
        if re.search(rf"\b{forbidden}\b", source):
            errors.append(f"forbidden MVP identifier {forbidden}")
    hash_call = re.search(r"hash\(meta\.bucket,\s*HashAlgorithm\.crc16[\s\S]*?NUM_BUCKETS\);", source)
    if not hash_call:
        errors.append("missing crc16 five-tuple hash bounded by NUM_BUCKETS")
    if re.search(r"(?:&\s*191|191\s*&)", source):
        errors.append("forbidden bitmask substitute for modulo-192 hash range")
    if errors:
        print("FAIL: static source checks", file=sys.stderr)
        print("\n".join(f"- {error}" for error in errors), file=sys.stderr)
        return 1
    print("PASS: static source checks passed (not a compiler-produced P4Info contract result)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
