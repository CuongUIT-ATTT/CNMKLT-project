#!/usr/bin/env python3
"""Validate the four-table contract against compiler-produced P4Info."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

EXPECTED = {
    "MyIngress.bucket_to_server": {
        "keys": [("meta.bucket", 32, "EXACT")],
        "actions": {
            "MyIngress.set_server": [("dip", 32), ("dmac", 48), ("port", 9)],
            "MyIngress.drop_default": [],
        },
        "size": 256,
    },
    "MyIngress.reverse_nat": {
        "keys": [
            ("std.ingress_port", 9, "EXACT"),
            ("hdr.ipv4.srcAddr", 32, "EXACT"),
            ("hdr.tcp.srcPort", 16, "EXACT"),
        ],
        "actions": {"MyIngress.restore_vip": [("vip_mac", 48)], "NoAction": []},
        "size": 16,
    },
    "MyIngress.backend_ips": {
        "keys": [("hdr.ipv4.dstAddr", 32, "EXACT")],
        "actions": {"MyIngress.mark_backend_ip": [], "NoAction": []},
        "size": 16,
    },
    "MyIngress.ipv4_forward_tbl": {
        "keys": [("hdr.ipv4.dstAddr", 32, "LPM")],
        "actions": {"MyIngress.forward_ipv4": [("dmac", 48), ("port", 9)], "MyIngress.drop_default": []},
        "size": 64,
    },
}


def load_p4info(path: Path):
    try:
        from google.protobuf import text_format
        from p4.config.v1 import p4info_pb2
    except ImportError as error:  # pragma: no cover - lab/package dependent
        raise RuntimeError(
            "BLOCKED: protobuf and P4Runtime Python bindings are required to parse P4Info"
        ) from error
    p4info = p4info_pb2.P4Info()
    text_format.Parse(path.read_text(encoding="utf-8"), p4info)
    return p4info


def normalize_match(match_type: int) -> str:
    # P4Runtime MatchType enum formatting is intentionally resolved from protobuf.
    from p4.config.v1 import p4info_pb2
    return p4info_pb2.MatchField.MatchType.Name(match_type)


def validate(path: Path) -> None:
    p4info = load_p4info(path)
    tables = {table.preamble.name: table for table in p4info.tables}
    actual_names = set(tables)
    if set(EXPECTED) != actual_names:
        raise ValueError(f"expected exactly {sorted(EXPECTED)}, got {sorted(actual_names)}")
    actions = {action.preamble.id: action for action in p4info.actions}
    for table_name, expectation in EXPECTED.items():
        table = tables[table_name]
        keys = [(field.name, field.bitwidth, normalize_match(field.match_type)) for field in table.match_fields]
        if keys != expectation["keys"]:
            raise ValueError(f"{table_name} keys mismatch: {keys}")
        if table.size != expectation["size"]:
            raise ValueError(f"{table_name} size {table.size} != {expectation['size']}")
        actual_actions = {}
        for ref in table.action_refs:
            action = actions[ref.id]
            actual_actions[action.preamble.name] = [(param.name, param.bitwidth) for param in action.params]
        if set(actual_actions) != set(expectation["actions"]):
            raise ValueError(
                f"{table_name} action set mismatch: "
                f"expected {sorted(expectation['actions'])}, got {sorted(actual_actions)}"
            )
        for action_name, params in expectation["actions"].items():
            if actual_actions[action_name] != params:
                raise ValueError(f"{table_name} action {action_name} mismatch: {actual_actions[action_name]}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("p4info", type=Path)
    args = parser.parse_args()
    if not args.p4info.exists():
        print(f"BLOCKED: compiler-produced P4Info is absent: {args.p4info}", file=sys.stderr)
        return 2
    try:
        validate(args.p4info)
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 2
    except Exception as error:
        print(f"FAIL: P4Info contract mismatch: {error}", file=sys.stderr)
        return 1
    print("PASS: compiler-produced P4Info matches exactly the four-table MVP contract")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
