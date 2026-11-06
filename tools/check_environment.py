#!/usr/bin/env python3
"""Record G0/G1a prerequisites and optional privileged network capability evidence."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone

TOOLS = {
    "python3": ["python3", "--version"],
    "p4c-bm2-ss": ["p4c-bm2-ss", "--version"],
    "simple_switch_grpc": ["simple_switch_grpc", "--version"],
    "mn": ["mn", "--version"],
    "ip": ["ip", "-Version"],
    "ethtool": ["ethtool", "--version"],
    "tcpdump": ["tcpdump", "--version"],
    "curl": ["curl", "--version"],
    "timeout": ["timeout", "--version"],
    "ss": ["ss", "--version"],
    "sha256sum": ["sha256sum", "--version"],
    "wrk": ["wrk", "--version"],
    "hping3": ["hping3", "--version"],
    "iperf3": ["iperf3", "--version"],
}
PYTHON_MODULES = {
    "yaml": "PyYAML",
    "grpc": "grpcio",
    "google.protobuf": "protobuf",
    "scapy": "scapy",
    "p4.config.v1.p4info_pb2": "P4Runtime protobuf bindings",
    "p4runtime_lib": "p4runtime_lib",
}


def discover(command: list[str]) -> dict[str, object]:
    executable = shutil.which(command[0])
    if executable is None:
        return {"available": False, "path": None, "version": None, "returncode": None}
    try:
        completed = subprocess.run(command, capture_output=True, text=True, check=False, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"available": False, "path": executable, "version": None, "returncode": None, "error": str(error)}
    output = (completed.stdout or completed.stderr).strip().splitlines()
    return {
        "available": completed.returncode == 0 or bool(output),
        "path": executable,
        "version": output[0] if output else f"exit={completed.returncode}",
        "returncode": completed.returncode,
    }


def discover_python_module(module: str, distribution: str) -> dict[str, object]:
    try:
        spec = importlib.util.find_spec(module)
    except ModuleNotFoundError:
        spec = None
    if spec is None:
        return {"available": False, "distribution": distribution, "origin": None}
    return {"available": True, "distribution": distribution, "origin": spec.origin}


def run_namespace_probe() -> dict[str, object]:
    """Create and remove a uniquely named namespace; preserve probe cleanup errors."""
    result: dict[str, object] = {"requested": True, "euid": os.geteuid()}
    if os.geteuid() != 0:
        result.update({"available": False, "classification": "BLOCKED", "reason": "effective UID is not root"})
        return result
    ip = shutil.which("ip")
    if ip is None:
        result.update({"available": False, "classification": "BLOCKED", "reason": "ip command is unavailable"})
        return result
    name = f"p4g1a-probe-{os.getpid()}-{int(time.time() * 1000)}"
    result["namespace"] = name
    cleanup_error: str | None = None
    try:
        created = subprocess.run([ip, "netns", "add", name], capture_output=True, text=True, check=False, timeout=10)
        result["create"] = {"returncode": created.returncode, "stderr": created.stderr.strip()}
        if created.returncode != 0:
            result.update({"available": False, "classification": "FAIL", "reason": "network namespace creation failed"})
            return result
        listed = subprocess.run([ip, "netns", "list"], capture_output=True, text=True, check=False, timeout=10)
        present = any(line.split(maxsplit=1)[0] == name for line in listed.stdout.splitlines())
        result["visible_after_create"] = present
        if not present:
            result.update({"available": False, "classification": "FAIL", "reason": "created namespace was not discoverable"})
            return result
        result.update({"available": True, "classification": "PASS"})
    except (OSError, subprocess.TimeoutExpired) as error:
        result.update({"available": False, "classification": "FAIL", "reason": str(error)})
    finally:
        deleted = subprocess.run([ip, "netns", "del", name], capture_output=True, text=True, check=False, timeout=10)
        result["cleanup"] = {"returncode": deleted.returncode, "stderr": deleted.stderr.strip()}
        if deleted.returncode != 0:
            cleanup_error = "failed to delete disposable network namespace"
        if cleanup_error:
            result["cleanup_error"] = cleanup_error
            result["available"] = False
            result["classification"] = "FAIL"
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--check-network-namespace", action="store_true")
    args = parser.parse_args()
    tools = {name: discover(command) for name, command in TOOLS.items()}
    modules = {name: discover_python_module(name, distribution) for name, distribution in PYTHON_MODULES.items()}
    report: dict[str, object] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "euid": os.geteuid(),
        },
        "tools": tools,
        "python_modules": modules,
    }
    if args.check_network_namespace:
        report["network_namespace_probe"] = run_namespace_probe()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    missing_tools = [name for name, value in tools.items() if not value["available"]]
    missing_modules = [name for name, value in modules.items() if not value["available"]]
    namespace = report.get("network_namespace_probe")
    blocked = bool(missing_tools or missing_modules)
    failed = isinstance(namespace, dict) and namespace.get("classification") == "FAIL"
    print(f"Wrote {args.output}")
    if missing_tools:
        print("BLOCKED tools: " + ", ".join(missing_tools))
    if missing_modules:
        print("BLOCKED Python modules: " + ", ".join(missing_modules))
    if isinstance(namespace, dict):
        print("Network namespace probe: " + str(namespace.get("classification")))
    if failed:
        return 1
    if blocked or (isinstance(namespace, dict) and namespace.get("classification") == "BLOCKED"):
        return 2
    print("PASS: all discovered prerequisites are available")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
