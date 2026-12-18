#!/usr/bin/env python3
"""Run bounded, safety-gated G2 distribution, failover, and recovery evidence."""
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
from controller.recovery_pin import release_closed_pins, safe_failback_state
from recovery_hold_runtime import close_flows, cleanup_flows, finish_crossing, stage_flows, start_crossing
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
from topology.host_setup import cleanup_host
from topology.mininet_topology import build_network, expected_interface_pairs
from topology.switch_launcher import SwitchProcess, launch_switch, stop_switch, validate_switch_command

RECEIPT_CONSUMPTION_DIR = "g2-preflight-consumed"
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
    protected = bool(getattr(args, "protect_failback", False))
    identity = load_pipeline_identity(p4info, pipeline_json, manifest, config.lab.device_id, recovery_pins=protected)
    expected = {
        "pipeline": identity.__dict__,
        "artifact_sha256": _artifact_hashes(p4info, pipeline_json, manifest, controller_config),
        "controller_source_sha256": _sha256_tree(ROOT / "controller"),
        "runner_sha256": _runner_hash(),
        "device_id": config.lab.device_id,
        "grpc_address": config.lab.grpc_address,
        "thrift_port": config.lab.thrift_port,
        "expected_interfaces": [name for _, name in expected_interface_pairs(config.lab)],
        "exercise_all_down": bool(args.exercise_all_down),
        "protect_failback": protected,
        "helper_sha256": sha256_file(TOOLS / "recovery_hold_runtime.py"),
        "holder_sha256": sha256_file(TOOLS / "recovery_hold_client.py"),
        "backend_sha256": sha256_file(ROOT / "services/backend_data/app.py"),
    }
    if getattr(args, "exercise_rps_ladder", False):
        expected["exercise_rps_ladder"] = True
        expected["rps_worker_sha256"] = sha256_file(TOOLS / "testcases-v2" / "tc01_rps_ladder.py")
    if getattr(args, "exercise_tc03", False):
        expected["exercise_tc03"] = True
        expected["tc03_sha256"] = {
            name: sha256_file(TOOLS / "acceptance_v2" / name)
            for name in ("tc03_runtime.py", "cases34.py")
        }
    return expected


def make_preflight(args: argparse.Namespace) -> dict[str, Any]:
    caps = effective_capabilities()
    if caps["euid"] != 0 or not caps["cap_net_admin"]:
        raise RuntimeError("BLOCKED: G2 preflight requires root and CAP_NET_ADMIN")
    runtime = runtime_python_evidence()
    if runtime["status"] != "PASS":
        raise RuntimeError("BLOCKED: selected isolated interpreter cannot satisfy the Mininet import contract")
    config = load_controller_config()
    expected = _expected(args, config)
    protected = bool(getattr(args, "protect_failback", False))
    if not protected:
        validate_p4info_contract(project_path(args.p4info, require_regular=True))
    P4InfoResolver.from_file(project_path(args.p4info, require_regular=True), recovery_pins=protected)
    safety = audit(config.lab, project_path(args.pipeline_json, require_regular=True), privileged=True)
    if safety["status"] != "PASS":
        raise RuntimeError(f"BLOCKED: G2 safety audit is {safety['status']}")
    return {
        "schema": "g2-preflight-v1",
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
        raise RuntimeError(f"BLOCKED: invalid G2 preflight receipt: {error}") from error
    if receipt.get("schema") != "g2-preflight-v1" or receipt.get("status") != "PASS":
        raise RuntimeError("BLOCKED: receipt is not a passing G2 preflight")
    try:
        issued = datetime.fromisoformat(str(receipt["generated_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError) as error:
        raise RuntimeError("BLOCKED: receipt has an invalid timestamp") from error
    if not 0 <= (datetime.now(timezone.utc) - issued).total_seconds() <= PRE_FLIGHT_MAX_AGE_SECONDS:
        raise RuntimeError("BLOCKED: G2 preflight receipt is stale")
    config = load_controller_config()
    expected = _expected(args, config)
    if any(receipt.get(key) != value for key, value in expected.items()):
        raise RuntimeError("BLOCKED: G2 receipt does not match current runner, controller, or compiler artifacts")
    fresh = audit(config.lab, project_path(args.pipeline_json, require_regular=True), privileged=True)
    if fresh["status"] != "PASS":
        raise RuntimeError(f"BLOCKED: fresh G2 collision revalidation is {fresh['status']}")
    if compare_ovs_baseline(receipt["safety_audit"]["ovs_baseline"], fresh["ovs_baseline"])["status"] != "PASS":
        raise RuntimeError("BLOCKED: protected OVS baseline changed before G2 topology creation")
    consumption_dir = safe_artifact_path(ROOT / "artifacts" / RECEIPT_CONSUMPTION_DIR)
    consumption_dir.mkdir(parents=True, exist_ok=True)
    consumed = safe_artifact_path(consumption_dir / f"{receipt['run_id']}-{sha256_file(receipt_path)}.json")
    try:
        descriptor = os.open(consumed, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as error:
        raise RuntimeError("BLOCKED: G2 preflight receipt was already consumed") from error
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump({"run_id": receipt["run_id"], "receipt": str(receipt_path.relative_to(ROOT)), "consumed_at": utc_now()}, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    receipt["consumption_receipt"] = str(consumed.relative_to(ROOT))
    receipt["fresh_revalidation"] = fresh
    return receipt


def _snapshot(state: Any, config: ControllerConfig) -> dict[str, Any]:
    assignments = bucket_assignments(state)
    if set(assignments) != set(range(config.bucket_count)):
        raise AcceptanceFailure("bucket snapshot does not cover all 192 entries")
    return {
        "entries": len(state.entries),
        "assignments": {str(bucket): assignments[bucket] for bucket in sorted(assignments)},
        "allocation_by_dip": dict(sorted(Counter(assignments.values()).items(), key=lambda item: str(item[0]))),
        "canonical_entries": [entry.canonical_key() for entry in sorted(state.entries, key=lambda item: item.match_key())],
    }


def _bucket_diff(before: Any, after: Any) -> dict[str, Any]:
    left, right = bucket_assignments(before), bucket_assignments(after)
    return {
        "changed": [bucket for bucket in sorted(left) if left[bucket] != right[bucket]],
        "unchanged": [bucket for bucket in sorted(left) if left[bucket] == right[bucket]],
    }


def _run_flow_sample(network: Any, config: ControllerConfig, *, phase: str, flows_per_client: int, port_base: int = 31000) -> dict[str, Any]:
    if not 1 <= flows_per_client <= MAX_FLOWS // 3:
        raise ValueError(f"flows per client must be between 1 and {MAX_FLOWS // 3}")
    events: list[dict[str, Any]] = []
    for client_index, client_name in enumerate(("c1", "c2", "c3")):
        client = network.get(client_name)
        source_ip = config.lab.by_name[client_name].ip
        for ordinal in range(flows_per_client):
            source_port = port_base + client_index * 100 + ordinal
            started_utc, started_monotonic = utc_now(), time.monotonic()
            output = client.cmd(
                f"curl -sS -D - --local-port {source_port} --connect-timeout 2 --max-time 5 http://{config.lab.vip_ip}/ 2>&1 || true"
            )
            duration_ms = round((time.monotonic() - started_monotonic) * 1000, 3)
            backend = next((line.split(":", 1)[1].strip() for line in output.splitlines() if line.lower().startswith("x-backend-id:")), None)
            success = "HTTP/" in output and " 200" in output and backend in {item.name for item in config.backends}
            events.append({
                "phase": phase,
                "client": client_name,
                "source_ip": source_ip,
                "source_port": source_port,
                "ordinal": ordinal,
                "started_at": started_utc,
                "duration_ms": duration_ms,
                "backend": backend,
                "success": success,
                "output": output,
            })
    counts = Counter(event["backend"] for event in events if event["success"])
    return {"events": events, "successful": sum(event["success"] for event in events), "distribution": dict(sorted(counts.items()))}


def _assert_flow_sample(sample: dict[str, Any], allowed: set[str], required: set[str]) -> None:
    failed = [event for event in sample["events"] if not event["success"]]
    unexpected = [event for event in sample["events"] if event["success"] and event["backend"] not in allowed]
    observed = set(sample["distribution"])
    if failed or unexpected or not required <= observed:
        raise AcceptanceFailure(f"flow sample failed: failed={len(failed)}, unexpected={len(unexpected)}, observed={sorted(observed)}")


def _probe_health(network: Any, config: ControllerConfig, machine: HealthStateMachine, backend: Any, events: list[dict[str, Any]]) -> bool:
    probe = network.get(config.policy.probe_host)
    started_utc, started_monotonic = utc_now(), time.monotonic()
    timeout_seconds = config.policy.timeout_ms / 1000
    output = probe.cmd(
        f"curl -sS -o /dev/null -w '%{{http_code}}' --connect-timeout {timeout_seconds:.3f} --max-time {timeout_seconds:.3f} http://{backend.dip}{config.policy.health_path} 2>&1 || true"
    )
    code_text = output.strip()
    status_code = int(code_text) if code_text.isdigit() else None
    transitioned = machine.observe(backend.name, status_code, time.monotonic())
    state = machine.backends[backend.name]
    events.append({
        "at": started_utc,
        "monotonic": started_monotonic,
        "duration_ms": round((time.monotonic() - started_monotonic) * 1000, 3),
        "probe_host": config.policy.probe_host,
        "probe_ip": config.lab.by_name[config.policy.probe_host].ip,
        "backend": backend.name,
        "url": f"http://{backend.dip}{config.policy.health_path}",
        "status_code": status_code,
        "output": output,
        "up": state.up,
        "successes": state.successes,
        "failures": state.failures,
        "transitioned": transitioned,
    })
    return transitioned


def _wait_for_health(network: Any, config: ControllerConfig, machine: HealthStateMachine, backend: Any, expected_up: bool, events: list[dict[str, Any]]) -> dict[str, Any]:
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        transitioned = _probe_health(network, config, machine, backend, events)
        if transitioned and machine.backends[backend.name].up == expected_up:
            return events[-1]
        time.sleep(config.policy.interval_ms / 1000)
    raise AcceptanceFailure(f"health transition timeout for {backend.name} to {'UP' if expected_up else 'DOWN'}")


def _stop_data(host: Any, backend: str) -> str:
    return host.cmd(f"BACKEND_ID={backend} sh {ROOT / 'topology/scripts/stop_backend.sh'} data")


def _start_data(host: Any, backend: str) -> str:
    return host.cmd(f"BACKEND_ID={backend} sh {ROOT / 'topology/scripts/start_backend.sh'} data")


def _all_down_capable(config: ControllerConfig, baseline: Any) -> bool:
    state = reassign_failed_buckets(config, baseline, set())
    entries = state.by_table().get(BUCKET_TABLE, ())
    return len(entries) == config.bucket_count and {entry.action.name for entry in entries} == {"MyIngress.drop_default"}


def run(args: argparse.Namespace) -> dict[str, Any]:
    if not args.operator_approved_runtime:
        raise RuntimeError("BLOCKED: --operator-approved-runtime is required")
    caps = effective_capabilities()
    if caps["euid"] != 0 or not caps["cap_net_admin"]:
        raise RuntimeError("BLOCKED: G2 runtime requires root and CAP_NET_ADMIN")
    receipt = consume_preflight(args.preflight, args)
    config = load_controller_config()
    protected = bool(getattr(args, "protect_failback", False))
    identity = load_pipeline_identity(args.p4info, args.pipeline_json, args.manifest, config.lab.device_id, recovery_pins=protected)
    resolver = P4InfoResolver.from_file(project_path(args.p4info, require_regular=True), recovery_pins=protected)
    baseline = build_desired_state(config)
    artifact_dir = _receipt_path(args.artifact_dir / receipt["run_id"])
    artifact_dir.mkdir(parents=True, exist_ok=False)
    result: dict[str, Any] = {"phase": "G2-runtime", "run_id": receipt["run_id"], "started_at": utc_now(), "status": "FAIL", "receipt": receipt, "pipeline": identity.__dict__, "cases": {}}
    network = None
    switch: SwitchProcess | None = None
    transport: BMv2P4RuntimeTransport | None = None
    captures: list[tuple[Any, Path, Path]] = []
    capture_pids: list[int] = []
    service_pids: list[str] = []
    held: list[Any] = []
    held_records: list[dict[str, Any]] = []
    expected_pins = ()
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
        for backend in config.backends:
            host = network.get(backend.name)
            host.cmd(f"CASE2_KEEPALIVE={int(protected)} BACKEND_ID={backend.name} sh {start} data")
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
        initial_snapshot = _snapshot(current, config)
        result["initial_bucket_snapshot"] = initial_snapshot
        if initial_snapshot["allocation_by_dip"] != {"10.0.0.11": 64, "10.0.0.12": 64, "10.0.0.13": 64}:
            raise AcceptanceFailure("initial allocation is not the verified 64/64/64 state")

        if getattr(args, "exercise_rps_ladder", False):
            # Only reached after fresh, matching, privileged receipt + exact baseline.
            import importlib.util
            path = TOOLS / "testcases-v2" / "tc01_rps_ladder.py"
            if sha256_file(path) != receipt["rps_worker_sha256"]:
                raise AcceptanceFailure("TC01 worker changed after receipt validation")
            spec = importlib.util.spec_from_file_location("tc01_rps_ladder", path)
            if spec is None or spec.loader is None:
                raise AcceptanceFailure("TC01 worker import unavailable")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            result["phase"] = "TC01-rps-ladder"
            result["cases"]["TC01"] = module.run_ladder(network)
            after = _snapshot(transport.read_managed_state(), config)
            if after != initial_snapshot:
                raise AcceptanceFailure("TC01 changed the confirmed baseline table state")
            result["post_traffic_readback_entries"] = after["entries"]
            result["status"] = result["cases"]["TC01"]["status"]
            return result

        if getattr(args, "exercise_tc03", False):
            if any(sha256_file(TOOLS / "acceptance_v2" / name) != digest
                   for name, digest in receipt["tc03_sha256"].items()):
                raise AcceptanceFailure("TC03 worker changed after receipt validation")
            from tools.acceptance_v2.tc03_runtime import run_tc03
            result["phase"] = "TC03-all-down"
            result["cases"]["TC03"] = run_tc03(network, config, current, reconciler, artifact_dir, captures, capture_pids)
            result["post_traffic_readback_entries"] = len(transport.read_managed_state().entries)
            result["status"] = result["cases"]["TC03"]["status"]
            return result

        for interface in [f"{config.lab.switch_name}-eth1", f"{config.lab.switch_name}-eth5", f"{config.lab.switch_name}-eth6", f"{config.lab.switch_name}-eth7"]:
            capture = _start_capture(interface, artifact_dir / "g2-01")
            captures.append(capture)
            capture_pids.append(capture[0].pid)
        healthy_sample = _run_flow_sample(network, config, phase="G2-01", flows_per_client=args.flows_per_client)
        _drain_captures()
        healthy_records = [_stop_capture(*capture) for capture in captures]
        captures.clear()
        _assert_flow_sample(healthy_sample, {"s1", "s2", "s3"}, {"s1", "s2", "s3"})
        representative = next(event for event in healthy_sample["events"] if event["success"])
        result["cases"]["G2-01"] = {
            "status": "PASS",
            "bucket_snapshot": initial_snapshot,
            "flows": healthy_sample,
            "captures": healthy_records,
            "representative_backend": representative["backend"],
            "representative_nat_proof": _require_nat(healthy_records, config, representative["backend"]),
        }

        s2 = next(backend for backend in config.backends if backend.name == "s2")
        t0 = {"at": utc_now(), "monotonic": time.monotonic(), "output": _stop_data(network.get("s2"), "s2")}
        health_events: list[dict[str, Any]] = []
        machine = HealthStateMachine(config.policy)
        # HealthStateMachine creates state lazily; only s2 is probed because s1
        # and s3 remain healthy throughout the selective-remap transition.
        t1 = _wait_for_health(network, config, machine, s2, False, health_events)
        failover_desired = reassign_failed_buckets(config, current, {"s1", "s3"})
        failover = reconciler.reconcile(failover_desired)
        if failover.status.value != "confirmed":
            raise AcceptanceFailure(f"failover reconciliation not confirmed: {failover.reason}")
        failover_state = failover.actual
        diff = _bucket_diff(current, failover_state)
        initial_assignments, failed_assignments = bucket_assignments(current), bucket_assignments(failover_state)
        expected_changed = {bucket for bucket, dip in initial_assignments.items() if dip == s2.dip}
        if set(diff["changed"]) != expected_changed or any(failed_assignments[bucket] == s2.dip for bucket in failed_assignments):
            raise AcceptanceFailure("failover map did not selectively remove s2 buckets")
        if any(failed_assignments[bucket] != initial_assignments[bucket] for bucket in diff["unchanged"]):
            raise AcceptanceFailure("failover modified a healthy bucket")
        t2 = {"at": utc_now(), "monotonic": time.monotonic(), "readback_entries": len(failover_state.entries)}
        for interface in [f"{config.lab.switch_name}-eth5", f"{config.lab.switch_name}-eth6", f"{config.lab.switch_name}-eth7"]:
            capture = _start_capture(interface, artifact_dir / "g2-02")
            captures.append(capture)
            capture_pids.append(capture[0].pid)
        failover_sample = _run_flow_sample(network, config, phase="G2-02", flows_per_client=args.flows_per_client, port_base=32000 if protected else 31000)
        _drain_captures()
        failover_records = [_stop_capture(*capture) for capture in captures]
        captures.clear()
        _assert_flow_sample(failover_sample, {"s1", "s3"}, {"s1", "s3"})
        if any(f"{s2.dip}.8080" in record["decoded"] for record in failover_records):
            raise AcceptanceFailure("new failover traffic reached s2 backend port")
        t3 = next(event for event in failover_sample["events"] if event["success"])
        result["cases"]["G2-02"] = {"status": "PASS", "timestamps": {"t0_stop": t0, "t1_down": t1, "t2_confirmed": t2, "t3_new_flow": t3}, "health_events": health_events, "bucket_diff": diff, "bucket_snapshot": _snapshot(failover_state, config), "flows": failover_sample, "captures": failover_records}

        t4 = {"at": utc_now(), "monotonic": time.monotonic(), "output": _start_data(network.get("s2"), "s2")}
        wait_for_http(network.get("s2"), "http://127.0.0.1/health", 200)
        recovery_before = failover_state
        if protected:
            recovery_before, expected_pins, held_records = stage_flows(
                network, config, current, failover_state, reconciler, held)
        t5 = _wait_for_health(network, config, machine, s2, True, health_events)
        recovery_health_only = transport.read_managed_state()
        if not Reconciler._matches(recovery_before, recovery_health_only):
            raise AcceptanceFailure("health recovery changed table state before explicit reintegration")
        if protected:
            start_crossing(held, held_records)
            reintegrated_desired = safe_failback_state(
                config, current, recovery_health_only, "s2", expected_pins, recovered_health_confirmed=True)
        else:
            reintegrated_desired = reintegrate_recovered_backend(config, current, recovery_health_only, "s2")
        reintegration = reconciler.reconcile(reintegrated_desired)
        if reintegration.status.value != "confirmed":
            raise AcceptanceFailure(f"controlled reintegration not confirmed: {reintegration.reason}")
        reintegrated = reintegration.actual
        reintegration_diff = _bucket_diff(recovery_health_only, reintegrated)
        if set(reintegration_diff["changed"]) != expected_changed or bucket_assignments(reintegrated) != initial_assignments:
            raise AcceptanceFailure("controlled reintegration did not restore exactly s2 historical buckets")
        t6 = {"at": utc_now(), "monotonic": time.monotonic(), "readback_entries": len(reintegrated.entries)}
        if protected:
            finish_crossing(held, held_records)
        recovery_sample = _run_flow_sample(network, config, phase="G2-03", flows_per_client=args.flows_per_client, port_base=33000 if protected else 31000)
        _assert_flow_sample(recovery_sample, {"s1", "s2", "s3"}, {"s2"})
        result["cases"]["G2-03"] = {"status": "PASS", "timestamps": {"t4_restart": t4, "t5_up": t5, "t6_reintegration_confirmed": t6}, "health_events": health_events, "health_only_snapshot": _snapshot(recovery_health_only, config), "reintegration_diff": reintegration_diff, "bucket_snapshot": _snapshot(reintegrated, config), "flows": recovery_sample}
        current = reintegrated
        if protected:
            close_flows(held)
            empty_pin_state = release_closed_pins(current, expected_pins, held_sockets_confirmed_closed=True)
            clean_pins = reconciler.reconcile(empty_pin_state)
            if clean_pins.status.value != "confirmed":
                raise AcceptanceFailure("pin removal after held client close was not confirmed")
            current = clean_pins.actual
            result["cases"]["G2-03"]["protection"] = {
                "status": "PASS", "connections_held": len(held_records), "requests_ok": 3 * len(held_records),
                "request_failures": 0, "socket_reconnects": 0, "client_tcp_retransmissions": 0,
                "registered_flows": held_records,
                "scope": "managed exact tuples; not a generic crash or zero-packet-loss proof",
            }

        if args.exercise_all_down:
            if not _all_down_capable(config, current):
                result["cases"]["G2-04"] = {"status": "DEFERRED", "reason": "explicit drop-state capability check failed"}
            else:
                result["cases"]["G2-04"] = {"status": "DEFERRED", "reason": "all-down requires a separate bounded fresh invocation"}
        else:
            result["cases"]["G2-04"] = {"status": "DEFERRED", "reason": "not requested"}
        result["post_traffic_readback_entries"] = len(transport.read_managed_state().entries)
        result["status"] = "PASS"
    except Exception as error:
        result["error"] = {"type": type(error).__name__, "message": str(error)}
        result["status"] = "BLOCKED" if isinstance(error, RuntimeError) and str(error).startswith("BLOCKED:") else "FAIL"
    finally:
        cleanup_flows(held, cleanup_errors)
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
            cleanup_services(network, config.lab, cleanup_errors)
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
    cases = parser.add_mutually_exclusive_group()
    cases.add_argument("--exercise-all-down", action="store_true")
    cases.add_argument("--exercise-rps-ladder", action="store_true", help="TC01 only; same flag required on fresh preflight")
    cases.add_argument("--exercise-tc03", action="store_true", help="TC03 only; same flag required on fresh preflight")
    parser.add_argument("--protect-failback", action="store_true",
                        help="requires isolated five-table Case 2 pipeline and fresh matching preflight")
    parser.add_argument("--preflight", type=Path, default=ROOT / "artifacts/g2-preflight.json")
    parser.add_argument("--artifact-dir", type=Path, default=ROOT / "artifacts/g2-runtime")
    parser.add_argument("--p4info", type=Path, default=ROOT / "build/load_balancer.p4info.txt")
    parser.add_argument("--pipeline-json", type=Path, default=ROOT / "build/load_balancer.json")
    parser.add_argument("--manifest", type=Path, default=ROOT / "build/pipeline-manifest.json")
    parser.add_argument("--controller-config", type=Path, default=ROOT / "config/controller.yaml")
    parser.add_argument("--election-id", type=int, default=1)
    parser.add_argument("--flows-per-client", type=int, default=DEFAULT_FLOWS_PER_CLIENT)
    args = parser.parse_args()
    if args.protect_failback and (args.exercise_rps_ladder or args.exercise_tc03):
        parser.error("--protect-failback cannot be combined with --exercise-rps-ladder or --exercise-tc03")
    # Each acceptance case has a separate receipt and output directory by default.
    if args.exercise_rps_ladder or args.exercise_tc03:
        tag = "tc01" if args.exercise_rps_ladder else "tc03"
        if args.preflight == ROOT / "artifacts/g2-preflight.json":
            args.preflight = ROOT / "artifacts" / f"{tag}-preflight.json"
        if args.artifact_dir == ROOT / "artifacts/g2-runtime":
            args.artifact_dir = ROOT / "artifacts" / f"{tag}-runtime"
    try:
        if args.preflight_only:
            receipt = make_preflight(args)
            target, digest = write_json(args.preflight, receipt)
            print(f"Wrote {target}\nartifact_sha256={digest}\nG2 preflight status: PASS")
            return 0
        result = run(args)
    except RuntimeError as error:
        result = {"phase": "G2-runtime", "status": "BLOCKED" if str(error).startswith("BLOCKED:") else "FAIL", "error": str(error), "finished_at": utc_now()}
    except Exception as error:
        result = {"phase": "G2-runtime", "status": "FAIL", "error": f"{type(error).__name__}: {error}", "finished_at": utc_now()}
    target, digest = write_json(args.artifact_dir / str(result.get("run_id", "unstarted")) / "result.json", result)
    print(f"Wrote {target}\nartifact_sha256={digest}\nG2 runtime status: {result['status']}")
    return {"PASS": 0, "BLOCKED": 2, "FAIL": 1}.get(result["status"], 1)


if __name__ == "__main__":
    raise SystemExit(main())
