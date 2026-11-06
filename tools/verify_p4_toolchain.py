#!/usr/bin/env python3
"""Read-only gate for the isolated experimental P4 toolchain.

The verifier deliberately runs import probes from the selected virtual
environment with Python isolated mode. A successful result proves that neither
PYTHONPATH nor an ambient system package is needed for P4Runtime bindings or
p4runtime_lib.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from datetime import datetime, timezone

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

    import_probe = run(
        [
            str(python),
            "-I",
            "-c",
            (
                "import importlib.metadata as metadata, json, grpc, google.protobuf, scapy, yaml; "
                "from p4.config.v1 import p4info_pb2; "
                "import p4runtime_lib; "
                "from pathlib import Path; import site; "
                "site_root=Path(site.getsitepackages()[0]).resolve(); "
                "assert Path(p4runtime_lib.__file__).resolve().is_relative_to(site_root); "
                "assert Path(p4info_pb2.__file__).resolve().is_relative_to(site_root); "
                "print(json.dumps({name: metadata.version(name) for name in "
                "['PyYAML', 'requests', 'grpcio', 'protobuf', 'scapy']}, sort_keys=True))"
            ),
        ],
        environment,
    )
    resolved_versions: dict[str, str | None] = {}
    if import_probe["returncode"] == 0:
        try:
            resolved_versions = json.loads(str(import_probe["stdout"]).strip())
        except json.JSONDecodeError:
            import_probe["returncode"] = 1
            import_probe["stderr"] = str(import_probe["stderr"]) + "\nFAIL: invalid isolated import version payload"
    distributions = {
        distribution: {"expected": expected, "resolved": resolved_versions.get(distribution)}
        for distribution, expected in EXPECTED_DISTRIBUTIONS.items()
    }

    commands = {name: command_gate(name, name, environment) for name in REQUIRED_COMMANDS}
    statuses = [import_probe["returncode"] == 0]
    statuses.extend(item["status"] == "PASS" for item in commands.values())
    statuses.extend(item["resolved"] == item["expected"] for item in distributions.values())
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "profile": profile,
        "root": str(root),
        "prefix": str(prefix),
        "venv": str(venv),
        "python": run([str(python), "-I", "--version"], environment),
        "python_import_gate": import_probe,
        "distributions": distributions,
        "commands": commands,
        "environment_policy": {
            "pythonpath": "unset",
            "path_prefix": str(prefix / "bin"),
            "library_prefix": str(prefix / "lib"),
        },
        "status": "PASS" if all(statuses) else "FAIL",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {args.output}")
    print(f"{report['status']}: isolated toolchain verification")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
