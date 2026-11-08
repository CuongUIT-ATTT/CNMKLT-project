#!/usr/bin/env python3
"""Read-only selected-interpreter verification for the experimental P4 toolchain.

The selected venv deliberately exposes Ubuntu's system site-packages so the
apt-owned Mininet runtime can be imported under ``python -I``.  This is a
compatibility exception, not an isolation claim: every pinned dependency and
P4Runtime asset must still resolve from the selected venv.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from typing import Any

EXPECTED_DISTRIBUTIONS = {
    "PyYAML": "6.0.3",
    "requests": "2.32.5",
    "grpcio": "1.85.1",
    "protobuf": "6.33.6",
    "scapy": "2.8.0",
}
REQUIRED_COMMANDS = ("p4c-bm2-ss", "simple_switch_grpc", "mn", "tcpdump")


def run(command: list[str], environment: dict[str, str]) -> dict[str, object]:
    completed = subprocess.run(command, capture_output=True, text=True, check=False, timeout=30, env=environment)
    return {
        "command": command,
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }


def command_gate(name: str, executable: str, environment: dict[str, str]) -> dict[str, object]:
    path = shutil.which(executable, path=environment["PATH"])
    result: dict[str, object] = {"name": name, "path": path, "status": "FAIL"}
    if path is None:
        result["reason"] = "not found in isolated PATH"
        return result
    probe = run([path, "--version"], environment)
    # BMv2 accepts --help but not necessarily --version across revisions.
    if probe["returncode"] != 0 and executable == "simple_switch_grpc":
        probe = run([path, "--help"], environment)
    result["probe"] = probe
    result["status"] = "PASS" if probe["returncode"] == 0 else "FAIL"
    return result


def venv_system_site_packages(venv: Path) -> dict[str, object]:
    config = venv / "pyvenv.cfg"
    try:
        lines = config.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        return {"status": "FAIL", "path": str(config), "reason": str(error), "value": None}
    values = [
        line.split("=", 1)[1].strip()
        for line in lines
        if line.strip().startswith("include-system-site-packages") and "=" in line
    ]
    if len(values) != 1 or values[0] not in {"true", "false"}:
        return {"status": "FAIL", "path": str(config), "reason": "requires exactly one true/false include-system-site-packages setting", "value": None}
    return {"status": "PASS" if values[0] == "true" else "FAIL", "path": str(config), "value": values[0]}


IMPORT_PROBE = r'''
import importlib.metadata as metadata
import json
import site
import sys
from pathlib import Path

import grpc
import google.protobuf
import requests
import scapy
import yaml
from mininet.cli import CLI
from mininet.link import TCLink
from mininet.net import Mininet
from mininet.node import Host, Switch
from p4.config.v1 import p4info_pb2
import p4runtime_lib

venv_root = Path(sys.prefix).resolve()
venv_sites = [Path(path).resolve() for path in site.getsitepackages() if Path(path).resolve().is_relative_to(venv_root)]
system_sites = [Path(path).resolve() for path in sys.path if path and Path(path).is_dir() and not Path(path).resolve().is_relative_to(venv_root)]

def origin(module):
    filename = getattr(module, "__file__", None)
    if not filename:
        raise AssertionError(f"module has no file origin: {module.__name__}")
    return Path(filename).resolve()

def under_any(path, roots):
    return any(path.is_relative_to(root) for root in roots)

venv_modules = {
    "yaml": yaml,
    "requests": requests,
    "grpc": grpc,
    "google.protobuf": google.protobuf,
    "scapy": scapy,
    "p4.config.v1.p4info_pb2": p4info_pb2,
    "p4runtime_lib": p4runtime_lib,
}
mininet_modules = {
    "mininet.cli": sys.modules[CLI.__module__],
    "mininet.link": sys.modules[TCLink.__module__],
    "mininet.net": sys.modules[Mininet.__module__],
    "mininet.node": sys.modules[Host.__module__],
}
venv_origins = {name: str(origin(module)) for name, module in venv_modules.items()}
mininet_origins = {name: str(origin(module)) for name, module in mininet_modules.items()}
assert venv_sites, "selected venv has no site-packages path"
assert system_sites, "selected interpreter has no non-venv system site path"
assert all(under_any(Path(path), venv_sites) for path in venv_origins.values()), "pinned or P4Runtime module resolved outside selected venv"
assert all(under_any(Path(path), system_sites) and not under_any(Path(path), venv_sites) for path in mininet_origins.values()), "Mininet module did not resolve from system site-packages"
print(json.dumps({
    "python": {"executable": sys.executable, "version": sys.version},
    "venv_site_paths": [str(path) for path in venv_sites],
    "system_site_paths": [str(path) for path in system_sites],
    "venv_module_origins": venv_origins,
    "mininet_module_origins": mininet_origins,
    "distributions": {name: metadata.version(name) for name in ["PyYAML", "requests", "grpcio", "protobuf", "scapy", "mininet"]},
}, sort_keys=True))
'''


def parse_probe(probe: dict[str, object]) -> dict[str, object] | None:
    if probe["returncode"] != 0:
        return None
    try:
        return json.loads(str(probe["stdout"]).strip())
    except json.JSONDecodeError:
        probe["returncode"] = 1
        probe["stderr"] = str(probe["stderr"]) + "\nFAIL: invalid selected-interpreter import payload"
        return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    root = args.root.resolve()
    profile = "p4-2025-jun-01"
    prefix = root / "toolchains" / profile / "prefix"
    venv = root / "toolchains" / profile / "venv"
    python = venv / "bin" / "python"
    if not python.is_file():
        raise SystemExit(f"FAIL: selected virtual-environment Python is absent: {python}")

    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    environment["PATH"] = f"{prefix / 'bin'}:{venv / 'bin'}:{environment['PATH']}"
    library_paths = [str(prefix / "lib"), str(prefix / "lib64")]
    if environment.get("LD_LIBRARY_PATH"):
        library_paths.append(environment["LD_LIBRARY_PATH"])
    environment["LD_LIBRARY_PATH"] = ":".join(library_paths)
    environment["PKG_CONFIG_PATH"] = f"{prefix / 'lib' / 'pkgconfig'}:{prefix / 'lib64' / 'pkgconfig'}"
    environment["CMAKE_PREFIX_PATH"] = str(prefix)

    bridge = venv_system_site_packages(venv)
    import_probe = run([str(python), "-I", "-c", IMPORT_PROBE], environment)
    details = parse_probe(import_probe)
    resolved_versions = details["distributions"] if details else {}
    distributions = {
        distribution: {"expected": expected, "resolved": resolved_versions.get(distribution)}
        for distribution, expected in EXPECTED_DISTRIBUTIONS.items()
    }
    commands = {name: command_gate(name, name, environment) for name in REQUIRED_COMMANDS}
    statuses = [bridge["status"] == "PASS", import_probe["returncode"] == 0]
    statuses.extend(item["status"] == "PASS" for item in commands.values())
    statuses.extend(item["resolved"] == item["expected"] for item in distributions.values())
    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "profile": profile,
        "root": str(root),
        "prefix": str(prefix),
        "venv": str(venv),
        "python": run([str(python), "-I", "--version"], environment),
        "system_site_packages": bridge,
        "python_import_gate": import_probe,
        "import_contract": details,
        "distributions": distributions,
        "commands": commands,
        "environment_policy": {
            "pythonpath": "unset",
            "isolation_mode": "-I",
            "system_site_packages": "controlled compatibility exception; origins are enforced",
            "path_prefix": str(prefix / "bin"),
            "library_prefix": str(prefix / "lib"),
        },
        "status": "PASS" if all(statuses) else "FAIL",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {args.output}")
    print(f"{report['status']}: selected-interpreter toolchain verification")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
