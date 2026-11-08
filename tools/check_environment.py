#!/usr/bin/env python3
"""Discover G1a and optional G3 capabilities without changing host state.

The default audit is unprivileged and read-only.  The disposable namespace probe
is restricted to ``--privileged-preflight`` and is never run by ``make check-env``.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from g1a_safety import ROOT, audit, project_path, runtime_python_evidence, safe_artifact_path, sha256_file, write_json
from topology.config import load_lab_config

COMMON_TOOLS = {
    "python3": ["python3", "--version"],
    "ip": ["ip", "-Version"],
    "ss": ["ss", "--version"],
    "sha256sum": ["sha256sum", "--version"],
}
G1A_TOOLS = {
    "simple_switch_grpc": ["simple_switch_grpc", "--version"],
    "mn": ["mn", "--version"],
    "ethtool": ["ethtool", "--version"],
    "tcpdump": ["tcpdump", "--version"],
    "curl": ["curl", "--version"],
    "timeout": ["timeout", "--version"],
}
G3_TOOLS = {
    "wrk": ["wrk", "--version"],
    "hping3": ["hping3", "--version"],
    "iperf3": ["iperf3", "--version"],
}
G1A_MODULES = {
    "yaml": "PyYAML",
}
G1B_MODULES = {
    "grpc": "grpcio",
    "google.protobuf": "protobuf",
    "p4.config.v1.p4info_pb2": "P4Runtime protobuf bindings",
    "p4runtime_lib": "p4runtime_lib",
}


def discover(command: list[str]) -> dict[str, object]:
    executable = shutil.which(command[0])
    if executable is None:
        return {"available": False, "path": None, "version": None, "returncode": None, "stdout": "", "stderr": ""}
    try:
        completed = subprocess.run(command, capture_output=True, text=True, check=False, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"available": False, "path": executable, "version": None, "returncode": None, "stdout": "", "stderr": str(error)}
    output = (completed.stdout or completed.stderr).strip().splitlines()
    return {
        "available": completed.returncode == 0,
        "path": executable,
        "version": output[0] if output else None,
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }


def discover_python_module(module: str, distribution: str) -> dict[str, object]:
    try:
        spec = importlib.util.find_spec(module)
    except ModuleNotFoundError:
        spec = None
    if spec is None:
        return {"available": False, "distribution": distribution, "origin": None}
    return {"available": True, "distribution": distribution, "origin": spec.origin}


def profile_status(required_tools: dict[str, dict[str, object]], required_modules: dict[str, dict[str, object]], extra_missing: list[str] | None = None) -> dict[str, object]:
    missing = [name for name, result in required_tools.items() if not result["available"]]
    missing.extend(name for name, result in required_modules.items() if not result["available"])
    if extra_missing:
        missing.extend(extra_missing)
    return {"status": "BLOCKED" if missing else "PASS", "missing_required": sorted(missing)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pipeline-json", type=Path, default=ROOT / "build" / "load_balancer.json")
    parser.add_argument("--privileged-preflight", action="store_true", help="root-only: records OVS baseline and creates/deletes one disposable namespace")
    args = parser.parse_args()

    try:
        output = safe_artifact_path(args.output)
    except ValueError as error:
        print(f"FAIL: unsafe output path: {error}", file=sys.stderr)
        return 1

    all_commands = {**COMMON_TOOLS, **G1A_TOOLS, **G3_TOOLS}
    tools = {name: discover(command) for name, command in all_commands.items()}
    modules = {name: discover_python_module(name, distribution) for name, distribution in {**G1A_MODULES, **G1B_MODULES}.items()}
    runtime_python = runtime_python_evidence()
    pipeline_missing: list[str] = []
    pipeline: dict[str, object]
    try:
        checked_pipeline = project_path(args.pipeline_json, require_regular=True)
        pipeline = {"available": True, "path": str(checked_pipeline.relative_to(ROOT)), "sha256": sha256_file(checked_pipeline)}
    except ValueError as error:
        pipeline = {"available": False, "reason": str(error)}
        pipeline_missing.append("compiled BMv2 JSON")

    g1a_tools = {name: tools[name] for name in {**COMMON_TOOLS, **G1A_TOOLS}}
    g1a_modules = {name: modules[name] for name in G1A_MODULES}
    g1a = profile_status(
        g1a_tools,
        g1a_modules,
        pipeline_missing + ([] if runtime_python["status"] == "PASS" else ["selected isolated Mininet import contract"]),
    )
    g3_missing = [name for name, result in G3_TOOLS.items() if not tools[name]["available"]]
    g3 = {"status": "READY" if not g3_missing else "OPTIONAL_MISSING", "missing_optional": sorted(g3_missing)}

    report: dict[str, Any] = {
        "mode": "privileged-preflight" if args.privileged_preflight else "read-only-audit",
        "platform": {"system": platform.system(), "release": platform.release(), "machine": platform.machine(), "python": platform.python_version()},
        "tools": tools,
        "python_modules": modules,
        "runtime_python": runtime_python,
        "pipeline": pipeline,
        "profiles": {"g1a": g1a, "g3": g3},
    }
    try:
        config = load_lab_config()
        report["safety_audit"] = audit(config, args.pipeline_json, privileged=args.privileged_preflight)
    except (OSError, ValueError) as error:
        report["safety_audit"] = {"status": "BLOCKED", "reason": str(error)}

    audit_status = report["safety_audit"]["status"]
    report["status"] = "FAIL" if audit_status == "FAIL" else "BLOCKED" if g1a["status"] == "BLOCKED" or audit_status == "BLOCKED" else "PASS"
    output, digest = write_json(output, report)
    print(f"Wrote {output}")
    print(f"artifact_sha256={digest}")
    print(f"G1a read-only audit: {report['status']}")
    print(f"G3 benchmark capability: {g3['status']}")
    return {"PASS": 0, "BLOCKED": 2, "FAIL": 1}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
