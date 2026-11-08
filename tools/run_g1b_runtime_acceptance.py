#!/usr/bin/env python3
"""Run one safety-gated G1b P4Runtime provisioning and VIP NAT acceptance case.

This is deliberately separate from the G1a runner: it owns a fresh BMv2 process,
a one-use G1b preflight receipt, its P4Runtime transport, and its own artifacts.
It never uses the legacy CLI, global cleanup, or mutating OVS commands.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import uuid
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from controller.config import load_controller_config
from controller.desired_state import MANAGED_TABLES, build_desired_state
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
from topology.host_setup import cleanup_host
from topology.mininet_topology import build_network, expected_interface_pairs
from topology.switch_launcher import SwitchProcess, launch_switch, stop_switch, validate_switch_command

RECEIPT_CONSUMPTION_DIR = "g1b-preflight-consumed"
DEFAULT_CAPTURE_SECONDS = 2.0


def _sha256_tree(directory: Path) -> dict[str, str]:
    if not directory.is_dir():
        raise RuntimeError(f"BLOCKED: controller source is absent: {directory}")
    files = [path for path in directory.rglob("*") if path.is_file() and "__pycache__" not in path.parts]
    return {str(path.relative_to(ROOT)): sha256_file(path) for path in sorted(files)}


def _artifact_hashes(p4info: Path, pipeline_json: Path, manifest: Path, controller_config: Path) -> dict[str, str]:
    return {
        "p4info": sha256_file(p4info),
        "pipeline_json": sha256_file(pipeline_json),
        "manifest": sha256_file(manifest),
        "controller_config": sha256_file(controller_config),
    }


def _receipt_path(path: Path) -> Path:
    return safe_artifact_path(project_path(path, artifact=True))


def make_preflight(args: argparse.Namespace) -> dict[str, Any]:
    capabilities = effective_capabilities()
    if capabilities["euid"] != 0 or not capabilities["cap_net_admin"]:
        raise RuntimeError("BLOCKED: G1b preflight requires root and CAP_NET_ADMIN")
    runtime = runtime_python_evidence()
    if runtime["status"] != "PASS":
        raise RuntimeError("BLOCKED: selected isolated interpreter cannot satisfy the Mininet import contract")
    config = load_controller_config()
    p4info = project_path(args.p4info, require_regular=True)
    pipeline_json = project_path(args.pipeline_json, require_regular=True)
    manifest = project_path(args.manifest, require_regular=True)
    controller_config = project_path(args.controller_config, require_regular=True)
    identity = load_pipeline_identity(p4info, pipeline_json, manifest, config.lab.device_id)
    validate_p4info_contract(p4info)
    P4InfoResolver.from_file(p4info)
    safety = audit(config.lab, pipeline_json, privileged=True)
    if safety["status"] != "PASS":
        raise RuntimeError(f"BLOCKED: G1b safety audit is {safety['status']}")
    receipt = {
        "schema": "g1b-preflight-v1",
        "run_id": uuid.uuid4().hex,
        "generated_at": utc_now(),
        "status": "PASS",
        "pipeline": identity.__dict__,
        "artifact_sha256": _artifact_hashes(p4info, pipeline_json, manifest, controller_config),
        "controller_source_sha256": _sha256_tree(ROOT / "controller"),
        "device_id": config.lab.device_id,
        "grpc_address": config.lab.grpc_address,
        "thrift_port": config.lab.thrift_port,
        "expected_interfaces": [name for _, name in expected_interface_pairs(config.lab)],
        "runtime_python": runtime,
        "p4info_contract": "PASS",
        "safety_audit": safety,
    }
    return receipt


def consume_preflight(path: Path, args: argparse.Namespace) -> dict[str, Any]:
    receipt_path = _receipt_path(path)
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"BLOCKED: invalid G1b preflight receipt: {error}") from error
    if receipt.get("schema") != "g1b-preflight-v1" or receipt.get("status") != "PASS":
        raise RuntimeError("BLOCKED: receipt is not a passing G1b preflight")
    try:
        issued = datetime.fromisoformat(str(receipt["generated_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError) as error:
        raise RuntimeError("BLOCKED: receipt has an invalid timestamp") from error
    if not 0 <= (datetime.now(timezone.utc) - issued).total_seconds() <= PRE_FLIGHT_MAX_AGE_SECONDS:
        raise RuntimeError("BLOCKED: G1b preflight receipt is stale")
    config = load_controller_config()
    p4info = project_path(args.p4info, require_regular=True)
    pipeline_json = project_path(args.pipeline_json, require_regular=True)
    manifest = project_path(args.manifest, require_regular=True)
    controller_config = project_path(args.controller_config, require_regular=True)
    identity = load_pipeline_identity(p4info, pipeline_json, manifest, config.lab.device_id)
    expected = {
        "pipeline": identity.__dict__,
        "artifact_sha256": _artifact_hashes(p4info, pipeline_json, manifest, controller_config),
        "controller_source_sha256": _sha256_tree(ROOT / "controller"),
        "device_id": config.lab.device_id,
        "grpc_address": config.lab.grpc_address,
        "thrift_port": config.lab.thrift_port,
        "expected_interfaces": [name for _, name in expected_interface_pairs(config.lab)],
    }
    if any(receipt.get(key) != value for key, value in expected.items()):
        raise RuntimeError("BLOCKED: G1b receipt does not match current controller or compiler artifacts")
    fresh = audit(config.lab, pipeline_json, privileged=True)
    if fresh["status"] != "PASS":
        raise RuntimeError(f"BLOCKED: fresh G1b collision revalidation is {fresh['status']}")
    if compare_ovs_baseline(receipt["safety_audit"]["ovs_baseline"], fresh["ovs_baseline"])["status"] != "PASS":
        raise RuntimeError("BLOCKED: protected OVS baseline changed before G1b topology creation")
    consumption_dir = safe_artifact_path(ROOT / "artifacts" / RECEIPT_CONSUMPTION_DIR)
    consumption_dir.mkdir(parents=True, exist_ok=True)
    consumed = safe_artifact_path(consumption_dir / f"{receipt['run_id']}-{sha256_file(receipt_path)}.json")
    try:
        descriptor = os.open(consumed, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as error:
        raise RuntimeError("BLOCKED: G1b preflight receipt was already consumed") from error
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump({"run_id": receipt["run_id"], "receipt": str(receipt_path.relative_to(ROOT)), "consumed_at": utc_now()}, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    receipt["consumption_receipt"] = str(consumed.relative_to(ROOT))
    receipt["fresh_revalidation"] = fresh
    return receipt


def _wait_for_grpc(transport: BMv2P4RuntimeTransport) -> None:
    future = transport.bindings.grpc.channel_ready_future(transport.channel)
    try:
        future.result(timeout=transport.timeout_seconds)
    except Exception as error:
        raise AcceptanceFailure(f"P4Runtime gRPC endpoint did not become ready: {error}") from error


def _start_capture(interface: str, artifact_dir: Path) -> tuple[subprocess.Popen[str], Path, Path]:
    tcpdump = shutil.which("tcpdump")
    if tcpdump is None:
        raise RuntimeError("BLOCKED: tcpdump is required for G1b evidence")
    artifact_dir.mkdir(parents=True, exist_ok=True)
    pcap = artifact_dir / f"capture-{interface}.pcap"
    log = artifact_dir / f"capture-{interface}.log"
    handle = log.open("w", encoding="utf-8")
    process = subprocess.Popen([tcpdump, "-U", "-nn", "-i", interface, "-w", str(pcap), "tcp"], stdout=handle, stderr=subprocess.STDOUT, text=True)
    handle.close()
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AcceptanceFailure(f"tcpdump exited on {interface}: {log.read_text(encoding='utf-8')}")
        if "listening on" in log.read_text(encoding="utf-8"):
            return process, pcap, log
        time.sleep(0.05)
    process.send_signal(signal.SIGINT)
    process.wait(timeout=5)
    raise AcceptanceFailure(f"tcpdump readiness timeout on {interface}")


def _validate_checksums(pcap: Path) -> int:
    try:
        from scapy.all import IP, TCP, Ether, rdpcap  # type: ignore[import-not-found]
    except ImportError as error:  # pragma: no cover - selected Ubuntu toolchain supplies scapy
        raise RuntimeError("BLOCKED: scapy is required to validate G1b packet checksums") from error
    checked = 0
    for packet in rdpcap(str(pcap)):
        if not packet.haslayer(IP) or not packet.haslayer(TCP):
            continue
        original_ip = int(packet[IP].chksum)
        original_tcp = int(packet[TCP].chksum)
        rebuilt = packet.copy()
        del rebuilt[IP].chksum
        del rebuilt[TCP].chksum
        reparsed = Ether(bytes(rebuilt))
        if int(reparsed[IP].chksum) != original_ip or int(reparsed[TCP].chksum) != original_tcp:
            raise AcceptanceFailure(f"checksum mismatch in {pcap}")
        checked += 1
    return checked


def _stop_capture(process: subprocess.Popen[str], pcap: Path, log: Path) -> dict[str, Any]:
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
        process.wait(timeout=5)
    decoded = subprocess.run(["tcpdump", "-ennvvvr", str(pcap)], text=True, capture_output=True, check=False, timeout=10)
    if decoded.returncode != 0:
        raise AcceptanceFailure(f"pcap decode failed for {pcap}: {decoded.stderr}")
    return {
        "pcap": str(pcap),
        "log": str(log),
        "pcap_sha256": sha256_file(pcap),
        "decoded": decoded.stdout,
        "checksum_validated_packets": _validate_checksums(pcap),
    }


def _require_nat(captures: list[dict[str, Any]], config: Any, backend_name: str) -> dict[str, Any]:
    backend = next(item for item in config.backends if item.name == backend_name)
    decoded = "\n".join(record["decoded"] for record in captures)
    vip_forward = f"> {config.lab.vip_ip}.80:"
    dnat = f"> {backend.dip}.8080:"
    reverse = f"{backend.dip}.8080 >"
    vip_reverse = f"{config.lab.vip_ip}.80 >"
    expected = (
        ("VIP ingress", vip_forward),
        ("DNAT", dnat),
        ("backend return", reverse),
        ("reverse SNAT", vip_reverse),
        ("backend destination MAC", backend.mac.lower()),
        ("VIP source MAC", config.lab.vip_mac.lower()),
    )
    normalized = decoded.lower()
    missing = [label for label, token in expected if token.lower() not in normalized]
    if missing:
        raise AcceptanceFailure(f"packet capture missing {missing}")
    return {
        "backend": backend.name,
        "dip": backend.dip,
        "required_tuples": [vip_forward, dnat, reverse, vip_reverse],
        "required_macs": [backend.mac, config.lab.vip_mac],
    }


def run(args: argparse.Namespace) -> dict[str, Any]:
    if not args.operator_approved_runtime:
        raise RuntimeError("BLOCKED: --operator-approved-runtime is required")
    if not 0 < args.capture_seconds <= 30:
        raise ValueError("capture duration must be between 0 and 30 seconds")
    capabilities = effective_capabilities()
    if capabilities["euid"] != 0 or not capabilities["cap_net_admin"]:
        raise RuntimeError("BLOCKED: G1b runtime requires root and CAP_NET_ADMIN")
    receipt = consume_preflight(args.preflight, args)
    config = load_controller_config()
    identity = load_pipeline_identity(args.p4info, args.pipeline_json, args.manifest, config.lab.device_id)
    resolver = P4InfoResolver.from_file(project_path(args.p4info, require_regular=True))
    desired = build_desired_state(config)
    if len(desired.entries) != 205 or set(entry.table for entry in desired.entries) != set(MANAGED_TABLES):
        raise AcceptanceFailure("G1b desired state does not contain the exact four-table 205-entry contract")
    artifact_dir = _receipt_path(args.artifact_dir / receipt["run_id"])
    artifact_dir.mkdir(parents=True, exist_ok=False)
    result: dict[str, Any] = {"phase": "G1b-runtime", "run_id": receipt["run_id"], "started_at": utc_now(), "status": "FAIL", "receipt": receipt, "pipeline": identity.__dict__, "desired_entry_count": len(desired.entries)}
    network = None
    switch: SwitchProcess | None = None
    transport: BMv2P4RuntimeTransport | None = None
    captures: list[tuple[subprocess.Popen[str], Path, Path]] = []
    capture_pids: list[int] = []
    cleanup_errors: list[str] = []
    service_pids: list[str] = []
    interfaces = [name for _, name in expected_interface_pairs(config.lab)]
    try:
        network, topo_switch, _cli = build_network(config.lab)
        network.start()
        result["topology"] = assert_topology(network, topo_switch, config.lab, artifact_dir)
        switch = launch_switch(config.lab, project_path(args.pipeline_json, require_regular=True), expected_interface_pairs(config.lab), artifact_dir / "bmv2.log")
        validate_switch_command(switch.command, config.lab, project_path(args.pipeline_json, require_regular=True), expected_interface_pairs(config.lab))
        result["switch"] = {"pid": switch.process.pid, "command": list(switch.command)}
        configure_and_validate_hosts(network, config.lab, artifact_dir, result)
        start = ROOT / "topology" / "scripts" / "start_backend.sh"
        for backend in config.backends:
            host = network.get(backend.name)
            host.cmd(f"BACKEND_ID={backend.name} sh {start} data")
            host.cmd(f"BACKEND_ID={backend.name} sh {start} health")
            wait_for_http(host, "http://127.0.0.1/health", 200)
            service_pids.extend((read_service_pid(host, backend.name, "data"), read_service_pid(host, backend.name, "health")))
        transport = BMv2P4RuntimeTransport(config.lab.grpc_address, project_path(args.p4info, require_regular=True), project_path(args.pipeline_json, require_regular=True), resolver)
        _wait_for_grpc(transport)
        journal = Journal(artifact_dir / "controller-journal.jsonl")
        reconciliation = Reconciler(transport, journal, identity, args.election_id).reconcile(desired)
        result["reconciliation"] = {"status": reconciliation.status.value, "reason": reconciliation.reason, "journal": str(journal.path), "actual_entries": len(reconciliation.actual.entries)}
        if reconciliation.status.value != "confirmed":
            raise AcceptanceFailure(f"P4Runtime reconciliation not confirmed: {reconciliation.reason}")
        for interface in [f"{config.lab.switch_name}-eth1", f"{config.lab.switch_name}-eth5", f"{config.lab.switch_name}-eth6", f"{config.lab.switch_name}-eth7"]:
            capture = _start_capture(interface, artifact_dir)
            captures.append(capture)
            capture_pids.append(capture[0].pid)
        response = network.get("c1").cmd("curl -sS -D - --connect-timeout 2 --max-time 5 http://10.0.0.100/ 2>&1 || true")
        backend_id = next((line.split(":", 1)[1].strip() for line in response.splitlines() if line.lower().startswith("x-backend-id:")), "")
        if "HTTP/" not in response or " 200" not in response or backend_id not in {backend.name for backend in config.backends}:
            raise AcceptanceFailure(f"VIP request did not produce identified HTTP 200: {response!r}")
        time.sleep(args.capture_seconds)
        stopped = [_stop_capture(*capture) for capture in captures]
        captures.clear()
        result["vip_request"] = {"response": response, "backend": backend_id, "nat_proof": _require_nat(stopped, config, backend_id), "captures": stopped}
        selected = next(item for item in config.backends if item.name == backend_id)
        negative_captures = []
        for interface in [f"{config.lab.switch_name}-eth5", f"{config.lab.switch_name}-eth6", f"{config.lab.switch_name}-eth7"]:
            capture = _start_capture(interface, artifact_dir / "direct-backend-negative")
            captures.append(capture)
            negative_captures.append(capture)
            capture_pids.append(capture[0].pid)
        direct = network.get("c1").cmd(f"curl -sS --connect-timeout 1 --max-time 2 http://{selected.dip}:8080/ 2>&1 || true")
        time.sleep(args.capture_seconds)
        negative_records = [_stop_capture(*capture) for capture in negative_captures]
        for capture in negative_captures:
            captures.remove(capture)
        if '"backend"' in direct or any(f"{selected.dip}.8080" in record["decoded"] for record in negative_records):
            raise AcceptanceFailure("direct backend DIP:8080 request reached a backend-facing port")
        result["direct_backend_negative"] = {"backend": backend_id, "output": direct, "captures": negative_records}
        after = transport.read_managed_state()
        if not Reconciler._matches(desired, after):
            raise AcceptanceFailure("managed table state drifted after traffic")
        result["post_traffic_readback_entries"] = len(after.entries)
        result["status"] = "PASS"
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
    parser.add_argument("--preflight", type=Path, default=ROOT / "artifacts" / "g1b-preflight.json")
    parser.add_argument("--artifact-dir", type=Path, default=ROOT / "artifacts" / "g1b-runtime")
    parser.add_argument("--p4info", type=Path, default=ROOT / "build" / "load_balancer.p4info.txt")
    parser.add_argument("--pipeline-json", type=Path, default=ROOT / "build" / "load_balancer.json")
    parser.add_argument("--manifest", type=Path, default=ROOT / "build" / "pipeline-manifest.json")
    parser.add_argument("--controller-config", type=Path, default=ROOT / "config" / "controller.yaml")
    parser.add_argument("--election-id", type=int, default=1)
    parser.add_argument("--capture-seconds", type=float, default=DEFAULT_CAPTURE_SECONDS)
    args = parser.parse_args()
    try:
        if args.preflight_only:
            receipt = make_preflight(args)
            target, digest = write_json(args.preflight, receipt)
            print(f"Wrote {target}\nartifact_sha256={digest}\nG1b preflight status: PASS")
            return 0
        result = run(args)
    except RuntimeError as error:
        result = {"phase": "G1b-runtime", "status": "BLOCKED" if str(error).startswith("BLOCKED:") else "FAIL", "error": str(error), "finished_at": utc_now()}
    except Exception as error:
        result = {"phase": "G1b-runtime", "status": "FAIL", "error": f"{type(error).__name__}: {error}", "finished_at": utc_now()}
    run_id = result.get("run_id", "unstarted")
    target = safe_artifact_path(args.artifact_dir / str(run_id) / "result.json")
    target, digest = write_json(target, result)
    print(f"Wrote {target}\nartifact_sha256={digest}\nG1b runtime status: {result['status']}")
    return {"PASS": 0, "BLOCKED": 2, "FAIL": 1}.get(result["status"], 1)


if __name__ == "__main__":
    raise SystemExit(main())
