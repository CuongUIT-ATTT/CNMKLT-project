#!/usr/bin/env python3
"""Bounded TC04 scale-out in a fresh eight-port controlled Mininet/BMv2 lab."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
import uuid
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(ROOT) not in os.sys.path:
    os.sys.path.insert(0, str(ROOT))
if str(TOOLS) not in os.sys.path:
    os.sys.path.insert(0, str(TOOLS))

from controller.config import ControllerConfig, load_controller_config
from controller.desired_state import (
    BUCKET_TABLE,
    bucket_assignments,
    build_desired_state,
    reassign_failed_buckets,
    reintegrate_recovered_backend,
)
from controller.health import HealthStateMachine
from controller.journal import Journal
from controller.p4info import P4InfoResolver
from controller.p4runtime_transport import BMv2P4RuntimeTransport
from controller.pipeline import load_pipeline_identity
from controller.reconciler import Reconciler
from check_p4info_contract import validate as validate_p4info_contract
from g1a_safety import (
    PRE_FLIGHT_MAX_AGE_SECONDS,
    audit,
    compare_ovs_baseline,
    effective_capabilities,
    project_path,
    runtime_python_evidence,
    safe_artifact_path,
    sha256_file,
    utc_now,
    write_json,
)
from run_g1a_runtime_acceptance import (
    AcceptanceFailure,
    assert_topology,
    cleanup_services,
    configure_and_validate_hosts,
    read_service_pid,
    verify_cleanup,
    wait_for_http,
)
from run_g1b_runtime_acceptance import (
    _artifact_hashes,
    _require_nat,
    _sha256_tree,
    _start_capture,
    _stop_capture,
    _wait_for_grpc,
)
from tools.acceptance_v2.cases34 import expanded_config
from tools.acceptance_v2.tc04_runtime import run_tc04, stop_s4_owned
from topology.host_setup import cleanup_host
from topology.mininet_topology import build_network, expected_interface_pairs
from topology.switch_launcher import SwitchProcess, launch_switch, stop_switch, validate_switch_command

RECEIPT_CONSUMPTION_DIR = "tc04-preflight-consumed"
MAX_FLOWS = 96
DEFAULT_FLOWS_PER_CLIENT = 16
CAPTURE_DRAIN_SECONDS = 1.0


def _drain_captures() -> None:
    """Allow tcpdump to flush a short, bounded traffic window before SIGINT."""
    time.sleep(CAPTURE_DRAIN_SECONDS)


def _runner_hash() -> str:
    return sha256_file(Path(__file__))


def _receipt_path(path: Path) -> Path:
    return safe_artifact_path(project_path(path, artifact=True))


def _expected(args: argparse.Namespace, config: ControllerConfig) -> dict[str, Any]:
    p4info = project_path(args.p4info, require_regular=True)
    pipeline_json = project_path(args.pipeline_json, require_regular=True)
    manifest = project_path(args.manifest, require_regular=True)
    controller_config = project_path(args.controller_config, require_regular=True)
    identity = load_pipeline_identity(p4info, pipeline_json, manifest, config.lab.device_id)
    return {
        "pipeline": identity.__dict__,
        "artifact_sha256": _artifact_hashes(p4info, pipeline_json, manifest, controller_config),
        "controller_source_sha256": _sha256_tree(ROOT / "controller"),
        "runner_sha256": _runner_hash(),
        "device_id": config.lab.device_id,
        "grpc_address": config.lab.grpc_address,
        "thrift_port": config.lab.thrift_port,
        "expected_interfaces": [name for _, name in expected_interface_pairs(config.lab)],
        "case": "TC04-add-s4",
        "tc04_source_sha256": {name: sha256_file(TOOLS / "acceptance_v2" / name) for name in ("cases34.py", "tc04_runtime.py")},
    }


def make_preflight(args: argparse.Namespace) -> dict[str, Any]:
    caps = effective_capabilities()
    if caps["euid"] != 0 or not caps["cap_net_admin"]:
        raise RuntimeError("BLOCKED: TC04 preflight requires root and CAP_NET_ADMIN")
    runtime = runtime_python_evidence()
    if runtime["status"] != "PASS":
        raise RuntimeError("BLOCKED: selected isolated interpreter cannot satisfy the Mininet import contract")
    config = expanded_config(load_controller_config())
    expected = _expected(args, config)
    validate_p4info_contract(project_path(args.p4info, require_regular=True))
    P4InfoResolver.from_file(project_path(args.p4info, require_regular=True))
    safety = audit(config.lab, project_path(args.pipeline_json, require_regular=True), privileged=True)
    if safety["status"] != "PASS":
        raise RuntimeError(f"BLOCKED: G2 safety audit is {safety['status']}")
    return {
        "schema": "tc04-preflight-v1",
        "run_id": uuid.uuid4().hex,
        "generated_at": utc_now(),
        "status": "PASS",
        **expected,
        "runtime_python": runtime,
        "p4info_contract": "PASS",
        "safety_audit": safety,
    }


def consume_preflight(path: Path, args: argparse.Namespace) -> dict[str, Any]:
    receipt_path = _receipt_path(path)
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"BLOCKED: invalid TC04 preflight receipt: {error}") from error
    if receipt.get("schema") != "tc04-preflight-v1" or receipt.get("status") != "PASS":
        raise RuntimeError("BLOCKED: receipt is not a passing TC04 preflight")
    try:
        issued = datetime.fromisoformat(str(receipt["generated_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError) as error:
        raise RuntimeError("BLOCKED: receipt has an invalid timestamp") from error
    if not 0 <= (datetime.now(timezone.utc) - issued).total_seconds() <= PRE_FLIGHT_MAX_AGE_SECONDS:
        raise RuntimeError("BLOCKED: TC04 preflight receipt is stale")
    config = expanded_config(load_controller_config())
    expected = _expected(args, config)
    if any(receipt.get(key) != value for key, value in expected.items()):
        raise RuntimeError("BLOCKED: TC04 receipt does not match current runner, controller, or compiler artifacts")
    fresh = audit(config.lab, project_path(args.pipeline_json, require_regular=True), privileged=True)
    if fresh["status"] != "PASS":
        raise RuntimeError(f"BLOCKED: fresh TC04 collision revalidation is {fresh['status']}")
    if compare_ovs_baseline(receipt["safety_audit"]["ovs_baseline"], fresh["ovs_baseline"])["status"] != "PASS":
        raise RuntimeError("BLOCKED: protected OVS baseline changed before G2 topology creation")
    consumption_dir = safe_artifact_path(ROOT / "artifacts" / RECEIPT_CONSUMPTION_DIR)
    consumption_dir.mkdir(parents=True, exist_ok=True)
    consumed = safe_artifact_path(consumption_dir / f"{receipt['run_id']}-{sha256_file(receipt_path)}.json")
    try:
        descriptor = os.open(consumed, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as error:
        raise RuntimeError("BLOCKED: TC04 preflight receipt was already consumed") from error
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump({"run_id": receipt["run_id"], "receipt": str(receipt_path.relative_to(ROOT)), "consumed_at": utc_now()}, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    receipt["consumption_receipt"] = str(consumed.relative_to(ROOT))
    receipt["fresh_revalidation"] = fresh
    return receipt


def run(args: argparse.Namespace) -> dict[str, Any]:
    if not args.operator_approved_runtime:
        raise RuntimeError("BLOCKED: --operator-approved-runtime is required")
    caps = effective_capabilities()
    if caps["euid"] != 0 or not caps["cap_net_admin"]:
        raise RuntimeError("BLOCKED: TC04 runtime requires root and CAP_NET_ADMIN")
    receipt = consume_preflight(args.preflight, args)
    base = load_controller_config()
    config = expanded_config(base)
    identity = load_pipeline_identity(args.p4info, args.pipeline_json, args.manifest, config.lab.device_id)
    resolver = P4InfoResolver.from_file(project_path(args.p4info, require_regular=True))
    baseline = build_desired_state(base)
    artifact_dir = _receipt_path(args.artifact_dir / receipt["run_id"])
    artifact_dir.mkdir(parents=True, exist_ok=False)
    result: dict[str, Any] = {"phase": "TC04-runtime", "run_id": receipt["run_id"], "started_at": utc_now(), "status": "FAIL", "receipt": receipt, "pipeline": identity.__dict__, "cases": {}}
    network = None
    switch: SwitchProcess | None = None
    transport: BMv2P4RuntimeTransport | None = None
    captures: list[tuple[Any, Path, Path]] = []
    capture_pids: list[int] = []
    service_pids: list[str] = []
    owned_s4: list = []
    cleanup_errors: list[str] = []
    interfaces = [name for _, name in expected_interface_pairs(config.lab)]
    try:
        network, topo_switch, _cli = build_network(config.lab)
        network.start()
        result["topology"] = assert_topology(network, topo_switch, config.lab, artifact_dir)
        switch = launch_switch(config.lab, project_path(args.pipeline_json, require_regular=True), expected_interface_pairs(config.lab), artifact_dir / "bmv2.log")
        validate_switch_command(switch.command, config.lab, project_path(args.pipeline_json, require_regular=True), expected_interface_pairs(config.lab))
        result["switch"] = {"pid": switch.process.pid, "command": list(switch.command)}
        configure_and_validate_hosts(network, config.lab, artifact_dir, result)
        start = ROOT / "topology/scripts/start_backend.sh"
        for backend in base.backends:
            host = network.get(backend.name)
            host.cmd(f"BACKEND_ID={backend.name} sh {start} data")
            host.cmd(f"BACKEND_ID={backend.name} sh {start} health")
            wait_for_http(host, "http://127.0.0.1/health", 200)
            service_pids.extend((read_service_pid(host, backend.name, "data"), read_service_pid(host, backend.name, "health")))
        transport = BMv2P4RuntimeTransport(config.lab.grpc_address, project_path(args.p4info, require_regular=True), project_path(args.pipeline_json, require_regular=True), resolver)
        _wait_for_grpc(transport)
        journal = Journal(artifact_dir / "controller-journal.jsonl")
        reconciler = Reconciler(transport, journal, identity, args.election_id)
        initial = reconciler.reconcile(baseline)
        if initial.status.value != "confirmed":
            raise AcceptanceFailure(f"initial P4Runtime reconciliation not confirmed: {initial.reason}")
        current = initial.actual
        observed = bucket_assignments(current)
        if len(observed) != 192 or Counter(observed.values()) != {"10.0.0.11":64, "10.0.0.12":64, "10.0.0.13":64}:
            raise AcceptanceFailure("TC04 wrong original three-backend map")
        result["initial_bucket_snapshot"] = observed
        result["cases"]["TC04"] = run_tc04(
            network, base, config, current, reconciler, artifact_dir,
            captures, capture_pids, owned_s4, service_pids,
        )
        result["status"] = result["cases"]["TC04"]["status"]
    except Exception as error:
        result["error"] = {"type": type(error).__name__, "message": str(error)}
        result["status"] = "BLOCKED" if isinstance(error, RuntimeError) and str(error).startswith("BLOCKED:") else "FAIL"
    finally:
        for capture in captures:
            try:
                _stop_capture(*capture)
            except Exception as error:
                cleanup_errors.append(f"capture cleanup: {error}")
        if transport is not None:
            try:
                transport.close()
            except Exception as error:
                cleanup_errors.append(f"P4Runtime cleanup: {error}")
        if network is not None:
            stop_s4_owned(owned_s4, cleanup_errors)
            cleanup_services(network, base.lab, cleanup_errors)
            for host in config.lab.hosts:
                try:
                    cleanup_host(network.get(host.name), host)
                except Exception as error:
                    cleanup_errors.append(f"host cleanup {host.name}: {error}")
        switch_pid = switch.process.pid if switch else None
        try:
            stop_switch(switch)
        except Exception as error:
            cleanup_errors.append(f"BMv2 cleanup: {error}")
        if network is not None:
            try:
                network.stop()
            except Exception as error:
                cleanup_errors.append(f"Mininet cleanup: {error}")
        result["cleanup"] = verify_cleanup(interfaces, switch_pid, capture_pids, service_pids, cleanup_errors)
        post = audit(config.lab, project_path(args.pipeline_json, require_regular=True), privileged=True)
        result["protected_ovs_comparison"] = compare_ovs_baseline(receipt["safety_audit"]["ovs_baseline"], post.get("ovs_baseline", {}))
        if result["protected_ovs_comparison"]["status"] != "PASS":
            cleanup_errors.append("protected OVS baseline changed or was unavailable")
        result["finished_at"] = utc_now()
        if cleanup_errors:
            result["status"] = "FAIL"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight-only", action="store_true")
    parser.add_argument("--operator-approved-runtime", action="store_true")
    parser.add_argument("--preflight", type=Path, default=ROOT / "artifacts/g2-preflight.json")
    parser.add_argument("--artifact-dir", type=Path, default=ROOT / "artifacts/g2-runtime")
    parser.add_argument("--p4info", type=Path, default=ROOT / "build/load_balancer.p4info.txt")
    parser.add_argument("--pipeline-json", type=Path, default=ROOT / "build/load_balancer.json")
    parser.add_argument("--manifest", type=Path, default=ROOT / "build/pipeline-manifest.json")
    parser.add_argument("--controller-config", type=Path, default=ROOT / "config/controller.yaml")
    parser.add_argument("--election-id", type=int, default=1)
    args = parser.parse_args()
    try:
        if args.preflight_only:
            receipt = make_preflight(args)
            target, digest = write_json(args.preflight, receipt)
            print(f"Wrote {target}\nartifact_sha256={digest}\nTC04 preflight status: PASS")
            return 0
        result = run(args)
    except RuntimeError as error:
        result = {"phase": "G2-runtime", "status": "BLOCKED" if str(error).startswith("BLOCKED:") else "FAIL", "error": str(error), "finished_at": utc_now()}
    except Exception as error:
        result = {"phase": "G2-runtime", "status": "FAIL", "error": f"{type(error).__name__}: {error}", "finished_at": utc_now()}
    target, digest = write_json(args.artifact_dir / str(result.get("run_id", "unstarted")) / "result.json", result)
    print(f"Wrote {target}\nartifact_sha256={digest}\nTC04 runtime status: {result['status']}")
    return {"PASS": 0, "BLOCKED": 2, "FAIL": 1}.get(result["status"], 1)


if __name__ == "__main__":
    raise SystemExit(main())
