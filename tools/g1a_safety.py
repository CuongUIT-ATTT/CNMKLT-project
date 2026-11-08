#!/usr/bin/env python3
"""Side-effect-free G1a audit and privileged preflight helpers.

These helpers never create a Mininet topology, launch BMv2, or modify OVS.  The
only mutation is the explicitly requested, root-only disposable namespace probe.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import importlib
import json
import os
import site
import sys
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time
import uuid
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT_ROOT = ROOT / "artifacts"
PRE_FLIGHT_MAX_AGE_SECONDS = 300
PRE_FLIGHT_CONSUMPTION_DIR = "g1a-preflight-consumed"
PROTECTED_OVS_BRIDGES = ("s1", "s2", "s3", "s4")
FORBIDDEN_G1A_TOKENS = ("mn -c", "ovs-vsctl", "OVSSwitch", "OVSBridge", "pkill", "killall")

Command = Callable[[list[str], float], dict[str, Any]]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def command_output(command: list[str], timeout: float = 10.0) -> dict[str, Any]:
    try:
        completed = subprocess.run(command, text=True, capture_output=True, check=False, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"command": command, "returncode": None, "stdout": "", "stderr": str(error)}
    return {"command": command, "returncode": completed.returncode, "stdout": completed.stdout, "stderr": completed.stderr}


def _relative_to_root(path: Path) -> Path:
    try:
        return path.relative_to(ROOT)
    except ValueError as error:
        raise ValueError(f"path escapes project root: {path}") from error


def _reject_symlink_components(path: Path, stop: Path | None = None) -> None:
    stop = ROOT if stop is None else stop
    current = path
    while True:
        if current.exists() and current.is_symlink():
            raise ValueError(f"unsafe symlink in project-controlled path: {current}")
        if current == stop:
            return
        if current.parent == current:
            raise ValueError(f"path escapes project root: {path}")
        current = current.parent


def project_path(path: Path | str, *, require_regular: bool = False, artifact: bool = False) -> Path:
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    lexical = candidate.absolute()
    _relative_to_root(lexical)
    _reject_symlink_components(lexical)
    resolved = lexical.resolve(strict=False)
    _relative_to_root(resolved)
    if artifact:
        try:
            resolved.relative_to(ARTIFACT_ROOT.resolve())
        except ValueError as error:
            raise ValueError(f"artifact path must be below {ARTIFACT_ROOT}: {resolved}") from error
    if require_regular:
        try:
            mode = lexical.lstat().st_mode
        except FileNotFoundError as error:
            raise ValueError(f"required file is absent: {lexical}") from error
        if not stat.S_ISREG(mode):
            raise ValueError(f"required regular file is unsafe: {lexical}")
    return resolved


def safe_artifact_path(path: Path | str) -> Path:
    candidate = project_path(path, artifact=True)
    candidate.parent.mkdir(parents=True, exist_ok=True)
    _reject_symlink_components(candidate)
    if candidate.exists() and candidate.is_symlink():
        raise ValueError(f"refusing to overwrite artifact symlink: {candidate}")
    return candidate


def runtime_python_evidence() -> dict[str, Any]:
    """Validate the selected isolated interpreter's non-network Mininet contract."""
    venv_root = Path(sys.prefix).resolve()
    config = venv_root / "pyvenv.cfg"
    try:
        settings = config.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        return {"status": "BLOCKED", "reason": f"selected interpreter has no readable pyvenv.cfg: {error}", "python": sys.executable}
    bridge_values = [
        line.split("=", 1)[1].strip()
        for line in settings
        if line.strip().startswith("include-system-site-packages") and "=" in line
    ]
    if len(bridge_values) != 1 or bridge_values[0] != "true":
        return {
            "status": "BLOCKED",
            "reason": "selected interpreter requires exactly one include-system-site-packages = true setting",
            "python": sys.executable,
            "venv_config": str(config),
            "bridge_values": bridge_values,
        }
    venv_sites = [Path(path).resolve() for path in site.getsitepackages() if Path(path).resolve().is_relative_to(venv_root)]
    system_sites = [
        Path(path).resolve()
        for path in sys.path
        if path and Path(path).is_dir() and "dist-packages" in Path(path).parts and not Path(path).resolve().is_relative_to(venv_root)
    ]
    modules = ("mininet.cli", "mininet.link", "mininet.net", "mininet.node")
    origins: dict[str, str | None] = {}
    errors: list[str] = []
    for module_name in modules:
        try:
            module = importlib.import_module(module_name)
        except ImportError as error:
            errors.append(f"{module_name}: {error}")
            continue
        origin = getattr(module, "__file__", None)
        origins[module_name] = str(Path(origin).resolve()) if origin else None
    def under_any(origin: str | None, roots: list[Path]) -> bool:
        return bool(origin) and any(Path(origin).is_relative_to(root) for root in roots)
    if not sys.flags.isolated:
        errors.append("selected interpreter was not invoked with -I")
    if not venv_sites:
        errors.append("selected interpreter has no venv site-packages path")
    if not system_sites:
        errors.append("selected interpreter has no Ubuntu dist-packages path")
    for module_name, origin in origins.items():
        if under_any(origin, venv_sites):
            errors.append(f"{module_name} resolved from the venv, not system dist-packages")
        elif not under_any(origin, system_sites):
            errors.append(f"{module_name} resolved outside Ubuntu system dist-packages")
    return {
        "status": "PASS" if not errors and len(origins) == len(modules) else "BLOCKED",
        "python": {"executable": sys.executable, "version": sys.version, "isolated": bool(sys.flags.isolated)},
        "venv_config": str(config),
        "system_site_packages": bridge_values[0],
        "venv_site_paths": [str(path) for path in venv_sites],
        "system_site_paths": [str(path) for path in system_sites],
        "mininet_module_origins": origins,
        "errors": errors,
    }


def effective_capabilities() -> dict[str, Any]:
    fields: dict[str, str] = {}
    try:
        for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
            if line.startswith(("CapEff:", "CapPrm:", "NoNewPrivs:")):
                key, value = line.split(":", 1)
                fields[key] = value.strip()
        effective = int(fields.get("CapEff", "0"), 16)
    except (OSError, ValueError):
        effective = 0
    return {"euid": os.geteuid(), "cap_eff": fields.get("CapEff"), "cap_net_admin": bool(effective & (1 << 12)), "raw": fields}


def namespace_policy() -> dict[str, Any]:
    paths = (
        "/proc/sys/kernel/unprivileged_userns_clone",
        "/proc/sys/user/max_user_namespaces",
        "/proc/sys/kernel/apparmor_restrict_unprivileged_userns",
    )
    values: dict[str, Any] = {"unprivileged_userns_is_not_a_g1a_fallback": True}
    for name in paths:
        try:
            values[name] = Path(name).read_text(encoding="utf-8").strip()
        except OSError as error:
            values[name] = {"unavailable": str(error)}
    return values


def expected_lab_names(config: Any) -> dict[str, list[str]]:
    interfaces = [f"{config.switch_name}-eth{host.port}" for host in sorted(config.hosts, key=lambda item: item.port)]
    return {"switches": [config.switch_name], "interfaces": interfaces, "hosts": [host.name for host in config.hosts]}


def parse_interfaces(output: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in output.splitlines():
        match = re.match(r"\s*(\d+):\s+([^:@]+)", line)
        if match:
            result[match.group(2)] = match.group(1)
    return result


def list_interfaces(run: Command = command_output) -> dict[str, Any]:
    result = run(["ip", "-o", "link", "show"], 10.0)
    result["interfaces"] = parse_interfaces(str(result.get("stdout", "")))
    return result


def list_namespaces(run: Command = command_output) -> dict[str, Any]:
    result = run(["ip", "netns", "list"], 10.0)
    result["namespaces"] = [line.split(maxsplit=1)[0] for line in str(result.get("stdout", "")).splitlines() if line.strip()]
    return result


def list_switch_processes(run: Command = command_output) -> dict[str, Any]:
    result = run(["ps", "-eo", "pid=,lstart=,args="], 10.0)
    processes = []
    for row in str(result.get("stdout", "")).splitlines():
        if "simple_switch_grpc" not in row:
            continue
        fields = row.strip().split(maxsplit=6)
        if len(fields) == 7:
            processes.append({"pid": fields[0], "started": " ".join(fields[1:6]), "args": fields[6]})
    result["processes"] = processes
    return result


def list_listeners(ports: set[int], run: Command = command_output) -> dict[str, Any]:
    result = run(["ss", "-ltnp"], 10.0)
    result["listeners"] = [line for line in str(result.get("stdout", "")).splitlines() if any(f":{port}" in line for port in ports)]
    return result


def source_safety_proof() -> dict[str, Any]:
    sources = (
        ROOT / "tools" / "run_g1a_runtime_acceptance.py",
        ROOT / "topology" / "mininet_topology.py",
        ROOT / "topology" / "switch_launcher.py",
        ROOT / "topology" / "host_setup.py",
        ROOT / "topology" / "scripts" / "cleanup.sh",
        ROOT / "topology" / "scripts" / "stop_backend.sh",
    )
    violations: dict[str, list[str]] = {}
    hashes: dict[str, str] = {}
    for source in sources:
        text = source.read_text(encoding="utf-8")
        found = [token for token in FORBIDDEN_G1A_TOKENS if token in text]
        if found:
            violations[str(source.relative_to(ROOT))] = found
        hashes[str(source.relative_to(ROOT))] = sha256_file(source)
    return {"status": "PASS" if not violations else "FAIL", "forbidden_tokens": violations, "source_sha256": hashes, "switch_implementation": "BMv2PortOwner"}


def ovs_baseline(run: Command = command_output) -> dict[str, Any]:
    """Read only stable OVS identity evidence; does not infer absence on failure."""
    bridges = run(["ovs-vsctl", "--format=json", "--columns=_uuid,name,datapath_id,ports", "list", "Bridge"], 10.0)
    links = list_interfaces(run)
    if bridges.get("returncode") != 0 or links.get("returncode") != 0:
        return {"status": "BLOCKED", "reason": "authoritative OVS baseline unavailable", "bridges": bridges, "links": links}
    bridge_rows = str(bridges.get("stdout", ""))
    protected = {name: {"interface_index": links["interfaces"].get(name), "present": name in links["interfaces"]} for name in PROTECTED_OVS_BRIDGES}
    return {
        "status": "PASS",
        "bridge_identity": bridge_rows,
        "bridge_identity_sha256": hashlib.sha256(bridge_rows.encode()).hexdigest(),
        "link_identity": protected,
        "bridges": bridges,
        "links": links,
    }


def compare_ovs_baseline(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    if before.get("status") != "PASS" or after.get("status") != "PASS":
        return {"status": "BLOCKED", "reason": "authoritative OVS comparison unavailable"}
    changed = before.get("bridge_identity_sha256") != after.get("bridge_identity_sha256") or before.get("link_identity") != after.get("link_identity")
    return {"status": "FAIL" if changed else "PASS", "before_digest": before.get("bridge_identity_sha256"), "after_digest": after.get("bridge_identity_sha256"), "protected_before": before.get("link_identity"), "protected_after": after.get("link_identity")}


def collision_report(config: Any, run: Command = command_output) -> dict[str, Any]:
    names = expected_lab_names(config)
    interfaces = list_interfaces(run)
    namespaces = list_namespaces(run)
    processes = list_switch_processes(run)
    grpc_port = int(config.grpc_address.rsplit(":", 1)[1])
    listeners = list_listeners({grpc_port, int(config.thrift_port)}, run)
    existing_interfaces = interfaces.get("interfaces", {})
    collisions = {
        "interfaces": [name for name in names["interfaces"] if name in existing_interfaces],
        "namespaces": [name for name in names["hosts"] if name in namespaces.get("namespaces", [])],
        "switch_name": [name for name in names["switches"] if name in existing_interfaces],
        "bmv2_processes": processes.get("processes", []),
        "control_listeners": listeners.get("listeners", []),
    }
    command_failure = any(record.get("returncode") not in (0,) for record in (interfaces, namespaces, processes, listeners))
    status = "BLOCKED" if command_failure else "FAIL" if any(collisions.values()) else "PASS"
    return {"status": status, "expected": names, "collisions": collisions, "commands": {"interfaces": interfaces, "namespaces": namespaces, "processes": processes, "listeners": listeners}}


def namespace_probe(run: Command = command_output) -> dict[str, Any]:
    caps = effective_capabilities()
    result: dict[str, Any] = {"requested": True, "capabilities": caps}
    if caps["euid"] != 0 or not caps["cap_net_admin"]:
        return {**result, "status": "BLOCKED", "reason": "root and CAP_NET_ADMIN are required"}
    name = f"p4g1a-probe-{os.getpid()}-{int(time.time() * 1000)}"
    result["namespace"] = name
    created = run(["ip", "netns", "add", name], 10.0)
    result["create"] = created
    try:
        if created.get("returncode") != 0:
            result.update({"status": "FAIL", "reason": "namespace creation failed"})
            return result
        listed = run(["ip", "netns", "list"], 10.0)
        result["list"] = listed
        if name not in [line.split(maxsplit=1)[0] for line in str(listed.get("stdout", "")).splitlines() if line.strip()]:
            result.update({"status": "FAIL", "reason": "created namespace was not discoverable"})
            return result
        result["status"] = "PASS"
        return result
    finally:
        deleted = run(["ip", "netns", "del", name], 10.0)
        result["delete"] = deleted
        if deleted.get("returncode") != 0:
            result.update({"status": "FAIL", "reason": "disposable namespace cleanup failed"})


def audit(config: Any, pipeline_json: Path, *, privileged: bool = False, run: Command = command_output) -> dict[str, Any]:
    pipeline = project_path(pipeline_json, require_regular=True)
    capabilities = effective_capabilities()
    collisions = collision_report(config, run)
    proof = source_safety_proof()
    report: dict[str, Any] = {
        "run_id": uuid.uuid4().hex,
        "generated_at": utc_now(),
        "mode": "privileged-preflight" if privileged else "read-only-audit",
        "pipeline": {"path": str(pipeline.relative_to(ROOT)), "sha256": sha256_file(pipeline)},
        "capabilities": capabilities,
        "namespace_policy": namespace_policy(),
        "collisions": collisions,
        "source_safety": proof,
        "protected_foreign_resources": {"ovs": "not inspected without approved privilege", "bridges": list(PROTECTED_OVS_BRIDGES)},
    }
    statuses = [collisions["status"], proof["status"]]
    if privileged:
        baseline = ovs_baseline(run)
        report["ovs_baseline"] = baseline
        report["protected_foreign_resources"] = {"ovs": baseline, "bridges": list(PROTECTED_OVS_BRIDGES)}
        probe = namespace_probe(run)
        report["namespace_probe"] = probe
        if capabilities["euid"] != 0 or not capabilities["cap_net_admin"]:
            statuses.append("BLOCKED")
        statuses.extend([baseline["status"], probe["status"]])
    report["status"] = "FAIL" if "FAIL" in statuses else "BLOCKED" if "BLOCKED" in statuses else "PASS"
    return report


def write_json(path: Path | str, value: dict[str, Any]) -> tuple[Path, str]:
    target = safe_artifact_path(path)
    target.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target, sha256_file(target)


def load_fresh_preflight(path: Path | str, config: Any, pipeline_json: Path) -> dict[str, Any]:
    target = project_path(path, require_regular=True, artifact=True)
    artifact = json.loads(target.read_text(encoding="utf-8"))
    if artifact.get("mode") != "privileged-preflight" or artifact.get("status") != "PASS":
        raise ValueError("preflight evidence is not a passing privileged preflight")

    # ``check_environment.py`` keeps tool-discovery evidence at the top level
    # and places the authoritative preflight record under ``safety_audit``.
    # Accept that documented envelope while continuing to support a direct audit
    # artifact; bind consumption to the complete immutable artifact either way.
    nested_audit = artifact.get("safety_audit")
    if nested_audit is None:
        data = artifact
    elif isinstance(nested_audit, dict):
        data = nested_audit.copy()
    else:
        raise ValueError("preflight evidence contains an invalid safety_audit record")

    if data.get("mode") != "privileged-preflight" or data.get("status") != "PASS":
        raise ValueError("preflight evidence is not a passing privileged preflight")
    run_id = data.get("run_id")
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("preflight evidence has an invalid run_id")
    try:
        issued = datetime.fromisoformat(str(data["generated_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError) as error:
        raise ValueError("preflight evidence has an invalid timestamp") from error
    age_seconds = (datetime.now(timezone.utc) - issued).total_seconds()
    if age_seconds < 0 or age_seconds > PRE_FLIGHT_MAX_AGE_SECONDS:
        raise ValueError("preflight evidence is stale")
    pipeline = project_path(pipeline_json, require_regular=True)
    expected = {"path": str(pipeline.relative_to(ROOT)), "sha256": sha256_file(pipeline)}
    if data.get("pipeline") != expected:
        raise ValueError("preflight evidence does not match the requested pipeline")
    expected_names = expected_lab_names(config)
    if data.get("collisions", {}).get("expected") != expected_names:
        raise ValueError("preflight evidence does not match the configured topology")
    data["artifact_path"] = str(target.relative_to(ROOT))
    data["artifact_sha256"] = sha256_file(target)
    return data


def consume_fresh_preflight(path: Path | str, config: Any, pipeline_json: Path) -> dict[str, Any]:
    """Atomically reserve one passing preflight artifact for exactly one run."""
    data = load_fresh_preflight(path, config, pipeline_json)
    receipt_dir = safe_artifact_path(ARTIFACT_ROOT / PRE_FLIGHT_CONSUMPTION_DIR)
    receipt_dir.mkdir(parents=True, exist_ok=True)
    receipt = safe_artifact_path(receipt_dir / f"{data['run_id']}-{data['artifact_sha256']}.json")
    evidence = {
        "run_id": data["run_id"],
        "preflight_artifact": data["artifact_path"],
        "preflight_sha256": data["artifact_sha256"],
        "consumed_at": utc_now(),
    }
    try:
        descriptor = os.open(receipt, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as error:
        raise ValueError("preflight evidence was already consumed") from error
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as destination:
            json.dump(evidence, destination, indent=2, sort_keys=True)
            destination.write("\n")
            destination.flush()
            os.fsync(destination.fileno())
    except Exception:
        receipt.unlink(missing_ok=True)
        raise
    data["consumption_receipt"] = str(receipt.relative_to(ROOT))
    return data
