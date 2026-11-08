#!/usr/bin/env python3
"""Run G1a's no-provisioning Ubuntu BMv2/Mininet acceptance checks.

This runner deliberately never uses P4Runtime or simple_switch_CLI.  The fresh
BMv2 instance receives only the compiled MVP JSON, therefore its P4 tables stay
at their default actions.  A VIP probe is evidence for the unprovisioned-drop
baseline only; it is not a NAT or backend-delivery test.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from topology.config import HostSpec, load_lab_config
from topology.host_setup import cleanup_host, configure_host, interface_name
from topology.mininet_topology import build_network, expected_interface_pairs
from topology.switch_launcher import SwitchProcess, launch_switch, stop_switch, validate_switch_command
from tools.g1a_safety import (
    audit,
    compare_ovs_baseline,
    consume_fresh_preflight,
    effective_capabilities,
    project_path,
    runtime_python_evidence,
    safe_artifact_path,
    sha256_file,
    write_json,
)

DEFAULT_CAPTURE_SECONDS = 3.0
SERVICE_TIMEOUT_SECONDS = 8.0


class AcceptanceFailure(RuntimeError):
    """An executed runtime acceptance criterion did not hold."""


@dataclass
class Capture:
    interface: str
    pcap: Path
    log: Path
    process: subprocess.Popen[str]
    started_at: str


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def command_output(command: list[str], timeout: float = 10.0) -> dict[str, Any]:
    completed = subprocess.run(command, text=True, capture_output=True, check=False, timeout=timeout)
    return {
        "command": command,
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }


def existing_switches() -> list[dict[str, str]]:
    completed = subprocess.run(["ps", "-eo", "pid=,args="], text=True, capture_output=True, check=False, timeout=10)
    matches: list[dict[str, str]] = []
    for row in completed.stdout.splitlines():
        if "simple_switch_grpc" not in row:
            continue
        pid, _, args = row.strip().partition(" ")
        matches.append({"pid": pid, "args": args})
    return matches


def occupied_listeners(ports: set[int]) -> list[str]:
    completed = subprocess.run(["ss", "-ltnp"], text=True, capture_output=True, check=False, timeout=10)
    lines = completed.stdout.splitlines()
    return [line for line in lines if any(f":{port}" in line for port in ports)]


def assert_fresh_switch_state(config: Any, pipeline_json: Path) -> dict[str, Any]:
    existing = existing_switches()
    listeners = occupied_listeners({int(config.grpc_address.rsplit(":", 1)[1]), config.thrift_port})
    result = {
        "pipeline_json": str(pipeline_json.resolve()),
        "pipeline_json_sha256": file_sha256(pipeline_json),
        "preexisting_switches": existing,
        "occupied_listeners": listeners,
        "control_plane_writes": "none: runner never imports or invokes P4Runtime/simple_switch_CLI",
        "table_state": "fresh process launched with compiled JSON; no table provisioning performed",
    }
    if existing:
        raise AcceptanceFailure(f"fresh-switch check failed: existing simple_switch_grpc processes: {existing}")
    if listeners:
        raise AcceptanceFailure(f"fresh-switch check failed: configured gRPC/Thrift listener already occupied: {listeners}")
    return result


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _strip_ansi(text: str) -> str:
    """Remove ANSI SGR escape sequences emitted by Mininet host shells."""
    return _ANSI_RE.sub("", text)


def assert_host_runtime(host: Any, spec: HostSpec, config: Any) -> None:
    device = interface_name(spec)
    links = _strip_ansi(host.cmd("ip -o link show"))
    names = {
        line.split(":", 2)[1].strip().split("@", 1)[0]
        for line in links.splitlines()
        if ":" in line
    }
    if names != {"lo", device}:
        raise AcceptanceFailure(f"{spec.name} has unexpected interfaces: {sorted(names)}")
    addresses = host.cmd(f"ip -o addr show dev {device}")
    if f"inet {spec.ip}/" not in _strip_ansi(addresses):
        raise AcceptanceFailure(
            f"{spec.name} lacks configured address {spec.ip} on {device}: "
            f"ip -o addr show dev {device} returned {addresses!r}"
        )
    routes = host.cmd("ip route show")
    if any(line.startswith("default ") for line in routes.splitlines()):
        raise AcceptanceFailure(f"{spec.name} has an unexpected default route: {routes}")
    bridge = host.cmd("bridge link show 2>&1 || true").strip()
    if bridge:
        raise AcceptanceFailure(f"{spec.name} has unexpected bridge membership: {bridge}")
    neighbours = host.cmd("ip neigh show")
    expected_neighbours = [(config.vip_ip, config.vip_mac)] + [
        (peer.ip, peer.mac) for peer in config.hosts if peer.name != spec.name
    ]
    normalized_neighbours = _strip_ansi(neighbours)
    for ip, mac in expected_neighbours:
        expected = f"{ip} dev {device} lladdr {mac} PERMANENT"
        if expected not in normalized_neighbours:
            raise AcceptanceFailure(f"{spec.name} static neighbour mismatch: expected {expected!r}, got {neighbours!r}")
    offload = host.cmd(f"ethtool -k {device}")
    for feature in ("tx-checksumming: off", "rx-checksumming: off", "generic-segmentation-offload: off", "generic-receive-offload: off"):
        if feature not in offload:
            raise AcceptanceFailure(f"{spec.name} offload setting is not disabled: {feature}")


def write_host_dump(host: Any, spec: HostSpec, artifact_dir: Path) -> Path:
    """Preserve raw host-namespace diagnostics, including validator input."""
    device = interface_name(spec)
    commands = {
        "link": "ip -o link show",
        "address": "ip -o addr show",
        "address_device": f"ip -o addr show dev {device}",
        "route": "ip route show",
        "neighbour": "ip neigh show",
        "bridge": "bridge link show 2>&1 || true",
        "offload": f"ethtool -k {device}",
    }
    dump = [f"host={spec.name}", f"interface={device}"]
    for name, command in commands.items():
        output = host.cmd(command)
        dump.extend((f"\n## {name}\n$ {command}\n{output.rstrip()}",))
    path = artifact_dir / f"{spec.name}-network.txt"
    path.write_text("\n".join(dump) + "\n", encoding="utf-8")
    return path


def configure_and_validate_hosts(network: Any, config: Any, artifact_dir: Path, result: dict[str, Any]) -> dict[str, str]:
    """Keep every host dump discoverable even if a later validation fails."""
    host_dumps: dict[str, str] = {}
    result["host_dumps"] = host_dumps
    for spec in config.hosts:
        host = network.get(spec.name)
        configure_host(host, config, spec)
        dump_path = write_host_dump(host, spec, artifact_dir)
        host_dumps[spec.name] = str(dump_path)
        assert_host_runtime(host, spec, config)
    return host_dumps


def assert_topology(network: Any, switch: Any, config: Any, artifact_dir: Path) -> dict[str, Any]:
    if switch.name != config.switch_name:
        raise AcceptanceFailure(f"switch name {switch.name!r} != configured {config.switch_name!r}")
    if type(switch).__name__ != "BMv2PortOwner":
        raise AcceptanceFailure(f"unexpected Mininet switch class: {type(switch).__name__}")
    if len(network.links) != len(config.hosts):
        raise AcceptanceFailure(f"expected {len(config.hosts)} host-to-switch links, got {len(network.links)}")
    expected_pairs = expected_interface_pairs(config)
    actual_interfaces = [f"{config.switch_name}-eth{port}" for port, _ in expected_pairs]
    missing = [name for name in actual_interfaces if not Path("/sys/class/net", name).exists()]
    if missing:
        raise AcceptanceFailure(f"missing BMv2-facing interfaces: {missing}")
    graph: list[dict[str, str]] = []
    for link in network.links:
        endpoints = {link.intf1.node.name, link.intf2.node.name}
        if config.switch_name not in endpoints or len(endpoints) != 2:
            raise AcceptanceFailure(f"unexpected topology edge: {sorted(endpoints)}")
        graph.append({"left": link.intf1.name, "left_node": link.intf1.node.name, "right": link.intf2.name, "right_node": link.intf2.node.name})
    (artifact_dir / "topology-graph.json").write_text(json.dumps(graph, indent=2) + "\n", encoding="utf-8")
    return {"switch": switch.name, "switch_class": type(switch).__name__, "expected_interface_pairs": expected_pairs, "topology_edges": graph}


def wait_for_http(host: Any, endpoint: str, expected_status: int, timeout_seconds: float = SERVICE_TIMEOUT_SECONDS) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    attempts: list[str] = []
    while time.monotonic() < deadline:
        output = host.cmd(f"curl -sS -o /tmp/g1a-http-body -w '%{{http_code}}' --max-time 1 {endpoint} 2>&1 || true").strip()
        attempts.append(output)
        if output.endswith(str(expected_status)):
            return {"expected_status": expected_status, "observed": output, "attempts": attempts}
        time.sleep(0.2)
    raise AcceptanceFailure(f"HTTP readiness timeout for {endpoint}: expected {expected_status}, observed {attempts}")


def read_service_pid(host: Any, backend: str, role: str) -> str:
    path = f"/tmp/p4-sdn-load-balancer/{backend}-{role}.pid"
    value = host.cmd(f"test -s {path} && cat {path} || true").strip()
    if not value.isdigit():
        raise AcceptanceFailure(f"missing or invalid {role} PID for {backend}: {value!r}")
    return value


def assert_process_alive(host: Any, pid: str, label: str) -> None:
    if host.cmd(f"kill -0 {pid} 2>/dev/null; printf '%s' $?").strip() != "0":
        raise AcceptanceFailure(f"{label} process {pid} is not alive")


def run_service_health_cycle(host: Any, backend: str, artifact_dir: Path) -> dict[str, Any]:
    start = ROOT / "topology" / "scripts" / "start_backend.sh"
    stop = ROOT / "topology" / "scripts" / "stop_backend.sh"
    commands: list[str] = []

    def invoke(command: str) -> None:
        commands.append(command)
        output = host.cmd(command)
        if output.strip():
            commands.append(f"output: {output.strip()}")

    invoke(f"BACKEND_ID={backend} sh {start} data")
    invoke(f"BACKEND_ID={backend} sh {start} health")
    ready_1 = wait_for_http(host, "http://127.0.0.1/health", 200)
    data_pid_before = read_service_pid(host, backend, "data")
    health_pid = read_service_pid(host, backend, "health")
    assert_process_alive(host, health_pid, f"{backend} health")
    invoke(f"BACKEND_ID={backend} sh {stop} data")
    assert_process_alive(host, health_pid, f"{backend} health after data stop")
    unavailable = wait_for_http(host, "http://127.0.0.1/health", 503)
    invoke(f"BACKEND_ID={backend} sh {start} data")
    ready_2 = wait_for_http(host, "http://127.0.0.1/health", 200)
    data_pid_after = read_service_pid(host, backend, "data")
    result = {
        "backend": backend,
        "sequence": "200 -> stop data -> 503 -> restart data -> 200",
        "data_pid_before": data_pid_before,
        "health_pid": health_pid,
        "data_pid_after": data_pid_after,
        "initial_ready": ready_1,
        "after_data_stop": unavailable,
        "after_restart": ready_2,
        "commands": commands,
    }
    (artifact_dir / f"{backend}-health-cycle.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def start_capture(interface: str, artifact_dir: Path) -> Capture:
    tcpdump = shutil.which("tcpdump")
    if tcpdump is None:
        raise RuntimeError("BLOCKED: tcpdump is not installed")
    pcap = artifact_dir / f"capture-{interface}.pcap"
    log = artifact_dir / f"capture-{interface}.log"
    handle = log.open("w", encoding="utf-8")
    process = subprocess.Popen(
        [tcpdump, "-U", "-nn", "-i", interface, "-w", str(pcap), "tcp and host 10.0.0.100 and port 80"],
        stdout=handle,
        stderr=subprocess.STDOUT,
        text=True,
    )
    handle.close()
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AcceptanceFailure(f"tcpdump did not stay alive on {interface}: {log.read_text(encoding='utf-8')}")
        if "listening on" in log.read_text(encoding="utf-8"):
            return Capture(interface=interface, pcap=pcap, log=log, process=process, started_at=utc_now())
        time.sleep(0.05)
    process.send_signal(signal.SIGINT)
    process.wait(timeout=5)
    raise AcceptanceFailure(f"tcpdump readiness timeout on {interface}: {log.read_text(encoding='utf-8')}")


def stop_capture(capture: Capture) -> dict[str, Any]:
    if capture.process.poll() is None:
        capture.process.send_signal(signal.SIGINT)
        try:
            capture.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            capture.process.kill()
            capture.process.wait(timeout=5)
    if not capture.pcap.exists():
        raise AcceptanceFailure(f"tcpdump did not create pcap for {capture.interface}")
    decoded = command_output(["tcpdump", "-nn", "-r", str(capture.pcap)])
    if decoded["returncode"] != 0:
        raise AcceptanceFailure(f"unreadable pcap {capture.pcap}: {decoded['stderr']}")
    return {
        "interface": capture.interface,
        "pcap": str(capture.pcap),
        "log": str(capture.log),
        "started_at": capture.started_at,
        "stopped_at": utc_now(),
        "returncode": capture.process.returncode,
        "decoded": decoded,
        "pcap_sha256": file_sha256(capture.pcap),
    }


def cleanup_services(network: Any, config: Any, errors: list[str]) -> None:
    stop = ROOT / "topology" / "scripts" / "stop_backend.sh"
    for spec in config.hosts:
        if spec.role != "backend":
            continue
        host = network.get(spec.name)
        for role in ("data", "health"):
            try:
                host.cmd(f"BACKEND_ID={spec.name} sh {stop} {role}")
            except Exception as error:  # pragma: no cover - target cleanup
                errors.append(f"service cleanup {spec.name}/{role}: {error}")


def verify_cleanup(
    created_interfaces: list[str],
    switch_pid: int | None,
    capture_pids: list[int],
    service_pids: list[str],
    errors: list[str],
) -> dict[str, Any]:
    deadline = time.monotonic() + 3.0
    lingering_interfaces = [name for name in created_interfaces if Path("/sys/class/net", name).exists()]
    while lingering_interfaces and time.monotonic() < deadline:
        time.sleep(0.1)
        lingering_interfaces = [name for name in created_interfaces if Path("/sys/class/net", name).exists()]
    lingering_switches = [entry for entry in existing_switches() if switch_pid is not None and entry["pid"] == str(switch_pid)]
    lingering_captures = []
    for pid in capture_pids:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            continue
        except PermissionError:
            lingering_captures.append(str(pid))
        else:
            lingering_captures.append(str(pid))
    lingering_services: list[str] = []
    for pid in service_pids:
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            continue
        except PermissionError:
            lingering_services.append(pid)
        else:
            lingering_services.append(pid)
    report = {
        "lingering_interfaces": lingering_interfaces,
        "lingering_switches": lingering_switches,
        "lingering_capture_pids": lingering_captures,
        "lingering_service_pids": lingering_services,
        "cleanup_errors": errors,
    }
    if lingering_interfaces or lingering_switches or lingering_captures or lingering_services:
        errors.append("created runtime resources still exist after cleanup")
    return report


def run(args: argparse.Namespace) -> dict[str, Any]:
    if args.capture_seconds <= 0 or args.capture_seconds > 30:
        raise ValueError("capture duration must be greater than zero and no more than 30 seconds")
    if not args.operator_approved_runtime:
        raise RuntimeError("BLOCKED: --operator-approved-runtime is required")
    capabilities = effective_capabilities()
    if capabilities["euid"] != 0 or not capabilities["cap_net_admin"]:
        raise RuntimeError("BLOCKED: G1a runtime acceptance requires root and CAP_NET_ADMIN")
    if shutil.which("tcpdump") is None or shutil.which("curl") is None:
        raise RuntimeError("BLOCKED: tcpdump and curl are required for G1a runtime acceptance")

    interpreter = runtime_python_evidence()
    if interpreter["status"] != "PASS":
        raise RuntimeError(f"BLOCKED: selected isolated interpreter cannot satisfy the Mininet import contract: {interpreter}")
    config = load_lab_config()
    pipeline_json = project_path(args.pipeline_json, require_regular=True)
    artifact_dir = project_path(args.artifact_dir, artifact=True)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    preflight = consume_fresh_preflight(args.preflight, config, pipeline_json)
    # Revalidate immediately before any topology mutation.  A passing earlier
    # record alone is never sufficient to create the lab.
    fresh_audit = audit(config, pipeline_json, privileged=True)
    if fresh_audit["status"] != "PASS":
        raise RuntimeError(f"BLOCKED: fresh collision revalidation is {fresh_audit['status']}")
    fresh_ovs = compare_ovs_baseline(preflight["ovs_baseline"], fresh_audit["ovs_baseline"])
    if fresh_ovs["status"] != "PASS":
        raise RuntimeError(f"BLOCKED: OVS baseline changed before topology creation: {fresh_ovs}")
    result: dict[str, Any] = {
        "phase": "G1a-runtime",
        "run_id": preflight["run_id"],
        "started_at": utc_now(),
        "status": "FAIL",
        "scope_boundary": "No P4Runtime table writes, simple_switch_CLI provisioning, NAT, controller, bucket, or backend-delivery test is performed.",
        "operator_approved_runtime": True,
        "runtime_python": interpreter,
        "preflight": {"artifact_path": preflight["artifact_path"], "artifact_sha256": preflight["artifact_sha256"], "run_id": preflight["run_id"]},
        "fresh_revalidation": fresh_audit,
        "cases": [],
        "fresh_switch": assert_fresh_switch_state(config, pipeline_json),
    }
    network = None
    switch_process: SwitchProcess | None = None
    captures: list[Capture] = []
    cleanup_errors: list[str] = []
    capture_pids: list[int] = []
    service_pids: list[str] = []
    interface_names = [name for _, name in expected_interface_pairs(config)]
    try:
        network, switch, _cli = build_network(config)
        network.start()
        topology = assert_topology(network, switch, config, artifact_dir)
        result["cases"].append({"id": "G1A-LAB-TOPOLOGY", "status": "PASS", "evidence": topology})

        switch_process = launch_switch(config, pipeline_json, expected_interface_pairs(config), artifact_dir / "bmv2.log")
        time.sleep(0.5)
        if switch_process.process.poll() is not None:
            raise AcceptanceFailure("simple_switch_grpc exited during startup")
        result["switch_lifecycle"] = {
            "owner": "topology.switch_launcher.launch_switch",
            "pid": switch_process.process.pid,
            "command": list(switch_process.command),
            "metadata": str((artifact_dir / "bmv2.json")),
        }
        try:
            validate_switch_command(
                switch_process.command,
                config,
                pipeline_json,
                expected_interface_pairs(config),
            )
        except ValueError as error:
            raise AcceptanceFailure(str(error)) from error

        host_dumps = configure_and_validate_hosts(network, config, artifact_dir, result)
        result["cases"].append({"id": "G1A-LAB-HOST-CONFIG", "status": "PASS", "evidence": host_dumps})

        cycles = {}
        for spec in config.hosts:
            if spec.role == "backend":
                cycle = run_service_health_cycle(network.get(spec.name), spec.name, artifact_dir)
                cycles[spec.name] = cycle
                service_pids.extend([cycle["data_pid_before"], cycle["data_pid_after"], cycle["health_pid"]])
        result["cases"].append({"id": "G1A-LAB-HEALTH", "status": "PASS", "evidence": cycles})

        for interface in [f"{config.switch_name}-eth1", f"{config.switch_name}-eth5", f"{config.switch_name}-eth6", f"{config.switch_name}-eth7"]:
            capture = start_capture(interface, artifact_dir)
            captures.append(capture)
            capture_pids.append(capture.process.pid)
        probe = network.get("c1").cmd("curl -sS --connect-timeout 1 --max-time 2 http://10.0.0.100/ 2>&1 || true")
        time.sleep(args.capture_seconds)
        capture_records = [stop_capture(capture) for capture in captures]
        captures.clear()
        ingress = capture_records[0]["decoded"]["stdout"]
        backend = [record["decoded"]["stdout"] for record in capture_records[1:]]
        if not ingress.strip():
            raise AcceptanceFailure("VIP probe was not observed on client-facing lb-eth1 capture")
        if any(output.strip() for output in backend):
            raise AcceptanceFailure("unprovisioned VIP probe appeared on a backend-facing port")
        baseline = {"probe_output": probe, "captures": capture_records, "expectation": "ingress on lb-eth1 and no egress on lb-eth5/lb-eth6/lb-eth7"}
        result["cases"].append({"id": "G1A-UNPROVISIONED-DROP", "status": "PASS", "evidence": baseline})
        result["status"] = "PASS"
    except Exception as error:
        result["runtime_error"] = {"type": type(error).__name__, "message": str(error)}
        result["status"] = "BLOCKED" if isinstance(error, RuntimeError) and str(error).startswith("BLOCKED:") else "FAIL"
    finally:
        for capture in captures:
            try:
                stop_capture(capture)
            except Exception as error:  # pragma: no cover - target cleanup
                cleanup_errors.append(f"capture cleanup {capture.interface}: {error}")
        if network is not None:
            cleanup_services(network, config, cleanup_errors)
            for spec in config.hosts:
                try:
                    cleanup_host(network.get(spec.name), spec)
                except Exception as error:  # pragma: no cover - target cleanup
                    cleanup_errors.append(f"host cleanup {spec.name}: {error}")
        switch_pid = switch_process.process.pid if switch_process else None
        try:
            stop_switch(switch_process)
        except Exception as error:  # pragma: no cover - target cleanup
            cleanup_errors.append(f"switch cleanup: {error}")
        if network is not None:
            try:
                network.stop()
            except Exception as error:  # pragma: no cover - target cleanup
                cleanup_errors.append(f"Mininet cleanup: {error}")
        result["cleanup"] = verify_cleanup(interface_names, switch_pid, capture_pids, service_pids, cleanup_errors)
        post_audit = audit(config, pipeline_json, privileged=True)
        result["post_cleanup_audit"] = post_audit
        ovs_comparison = compare_ovs_baseline(preflight["ovs_baseline"], post_audit.get("ovs_baseline", {}))
        result["protected_ovs_comparison"] = ovs_comparison
        if ovs_comparison["status"] != "PASS":
            cleanup_errors.append("protected OVS baseline changed or could not be compared after cleanup")
        result["finished_at"] = utc_now()
        if cleanup_errors:
            result["status"] = "FAIL"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pipeline-json", type=Path, default=ROOT / "build" / "load_balancer.json")
    parser.add_argument("--artifact-dir", type=Path, default=ROOT / "artifacts" / "g1a-runtime")
    parser.add_argument("--preflight", type=Path, required=True)
    parser.add_argument("--operator-approved-runtime", action="store_true")
    parser.add_argument("--capture-seconds", type=float, default=DEFAULT_CAPTURE_SECONDS)
    args = parser.parse_args()
    try:
        result_path = safe_artifact_path(project_path(args.artifact_dir, artifact=True) / "result.json")
    except ValueError as error:
        print(f"FAIL: unsafe artifact path: {error}", file=sys.stderr)
        return 1
    try:
        result = run(args)
    except RuntimeError as error:
        status = "BLOCKED" if str(error).startswith("BLOCKED:") else "FAIL"
        result = {"phase": "G1a-runtime", "status": status, "started_at": utc_now(), "finished_at": utc_now(), "error": str(error)}
    except Exception as error:
        result = {"phase": "G1a-runtime", "status": "FAIL", "started_at": utc_now(), "finished_at": utc_now(), "error": f"{type(error).__name__}: {error}"}
    result_path, result_digest = write_json(result_path, result)
    print(f"Wrote {result_path}")
    print(f"artifact_sha256={result_digest}")
    print(f"G1a runtime status: {result['status']}")
    return {"PASS": 0, "BLOCKED": 2, "FAIL": 1}.get(result["status"], 1)


if __name__ == "__main__":
    raise SystemExit(main())
