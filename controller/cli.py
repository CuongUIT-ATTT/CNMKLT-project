"""Offline G1b controller commands.

This CLI deliberately has no live apply option.  It can validate and render state
only; a future separately reviewed runtime runner will own P4Runtime execution.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from controller.config import load_controller_config
from controller.desired_state import build_desired_state
from controller.pipeline import load_pipeline_identity



def render(state) -> list[dict[str, object]]:
    return [
        {
            "table": entry.table,
            "keys": [
                {"name": key.name, "value": key.value, "bitwidth": key.bitwidth, "match_type": key.match_type, "prefix_len": key.prefix_len}
                for key in entry.keys
            ],
            "action": {"name": entry.action.name, "params": list(entry.action.params)},
        }
        for entry in state.entries
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("validate", "render-desired-state", "dry-run-reconcile"))
    parser.add_argument("--p4info", type=Path, default=ROOT / "build" / "load_balancer.p4info.txt")
    parser.add_argument("--pipeline-json", type=Path, default=ROOT / "build" / "load_balancer.json")
    parser.add_argument("--manifest", type=Path, default=ROOT / "build" / "pipeline-manifest.json")
    args = parser.parse_args()
    try:
        config = load_controller_config()
        state = build_desired_state(config)
        if args.command == "validate":
            print(f"PASS: deterministic G1b config produces {len(state.entries)} managed entries")
            return 0
        identity = load_pipeline_identity(args.p4info, args.pipeline_json, args.manifest, config.lab.device_id)
        print(json.dumps({"pipeline": identity.__dict__, "entries": render(state)}, indent=2, sort_keys=True))
        return 0
    except RuntimeError as error:
        print(str(error))
        return 2
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"FAIL: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
