"""Bounded TC03 worker behind a separate preflight-bound controller runner.

Do not invoke as a command. Caller owns the fresh authorized Mininet namespace,
P4Runtime transport, bounded subprocesses, protected OVS audit and cleanup.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import re
from pathlib import Path
from typing import Any

from controller.config import ControllerConfig
from controller.health import HealthStateMachine
from controller.models import DesiredState, ReconciliationStatus
from controller.reconciler import Reconciler
from run_g1a_runtime_acceptance import AcceptanceFailure
from run_g1b_runtime_acceptance import _start_capture, _stop_capture
from run_g2_runtime_acceptance import _drain_captures, _probe_health, _stop_data, _wait_for_health, utc_now
from tools.acceptance_v2.cases34 import plan_tc03, verify_tc03_runtime_observation

PROBE_SOURCE_PORTS = (32200, 32201, 32202)
HTTP_RESPONSE_PATTERN = re.compile(r"^\s*HTTP/[0-9.]+\s+([1-5]\d\d)\b", re.MULTILINE)


def _probe_traffic_counts(
    pcap: Path, source_ip: str, expected_vip: str | None,
) -> dict[int, int]:
    from scapy.all import IP, TCP, PcapReader  # type: ignore[import-not-found]
    with PcapReader(str(pcap)) as reader:
        return dict(Counter(
            int(pkt[TCP].sport) for pkt in reader
            if IP in pkt and TCP in pkt and pkt[IP].src == source_ip and pkt[TCP].sport in PROBE_SOURCE_PORTS
            and (expected_vip is None or (pkt[IP].dst == expected_vip and pkt[TCP].dport == 80))
        ))


def _bounded_attempts(network: Any, config: ControllerConfig) -> list[dict[str, Any]]:
    c1 = network.get("c1")
    attempts = []
    for source_port in PROBE_SOURCE_PORTS:
        # Topology host executes curl only against its known internal IPv4 TCP VIP.
        # Use direct HTTP (no proxy) and enough total time for a bounded fail-closed timeout.
        output = c1.cmd(
            f"curl -4 --noproxy '*' -sS -D - -o /dev/null --local-port {source_port} "
            f"--connect-timeout 0.7 --max-time 0.9 http://{config.lab.vip_ip}/ 2>&1 "
            f"; printf '\\nTC03_CURL_STATUS=%d\\n' \"$?\""
        )
        match_exit = re.search(r"\bTC03_CURL_STATUS=(\d+)\s*$", output)
        match_http = HTTP_RESPONSE_PATTERN.search(output)
        if match_exit is None:
            raise AcceptanceFailure("TC03 did not capture curl exit status")
        rc = int(match_exit.group(1))
        code = int(match_http.group(1)) if match_http else None
        # A local addressing error is not evidence of a switch drop. This lab's
        # P4 drop is silent so only a TCP timeout (curl 28) is accepted as expected denial.
        if rc != 28 or code is not None:
            raise AcceptanceFailure(f"TC03 expected silent timeout, got curl={rc} http={code}")
        attempts.append({"source_port": source_port, "curl_exit": rc, "http_status": code, "at": utc_now()})
    return attempts


def run_tc03(
    network: Any, config: ControllerConfig, current: DesiredState, reconciler: Reconciler,
    artifact_dir: Path, captures: list, capture_pids: list[int],
) -> dict[str, Any]:
    """Requires a confirmed baseline and can only return PASS on actual observations."""
    if config.backend_order != ("s1", "s2", "s3") or config.bucket_count != 192:
        raise AcceptanceFailure("TC03 requires original s1/s2/s3-only topology")
    if captures:
        raise AcceptanceFailure("TC03 must start a fresh dedicated capture")
    machine = HealthStateMachine(config.policy)
    events: list[dict[str, Any]] = []
    baseline_health: dict[str, int] = {}
    stopped_at: dict[str, str] = {}

    for backend in config.backends:
        _probe_health(network, config, machine, backend, events)
        if events[-1]["status_code"] != 200:
            raise AcceptanceFailure(f"TC03 healthy baseline missing for {backend.name}")
        baseline_health[backend.name] = 200
    for backend in config.backends:
        _stop_data(network.get(backend.name), backend.name)
        stopped_at[backend.name] = utc_now()

    # The existing 20-second bounded poller requires the actual DOWN transition.
    down_at: dict[str, Any] = {}
    for backend in config.backends:
        down_at[backend.name] = _wait_for_health(network, config, machine, backend, False, events)
    health: dict[str, list[int | None]] = defaultdict(list)
    for e in events:
        health[e["backend"]].append(e["status_code"])

    desired = plan_tc03(config, current)
    result = reconciler.reconcile(desired)
    if result.status is not ReconciliationStatus.CONFIRMED:
        raise AcceptanceFailure(f"TC03 did not read back complete drop state: {result.reason}")
    actual = result.actual
    confirmed_at = utc_now()

    by_name = {"c1": config.lab.by_name["c1"].port, **{b.name:b.ingress_port for b in config.backends}}
    interfaces = {name:f"{config.lab.switch_name}-eth{port}" for name,port in by_name.items()}
    for interface in interfaces.values():
        capture = _start_capture(interface, artifact_dir / "tc03-all-down")
        captures.append(capture)
        capture_pids.append(capture[0].pid)
    attempts = _bounded_attempts(network, config)
    _drain_captures()
    capture_records = {}
    for name in interfaces:
        capture_records[name] = _stop_capture(*captures[0])
        captures.pop(0)

    source_ip = config.lab.by_name["c1"].ip
    ingress_by_port = _probe_traffic_counts(Path(capture_records["c1"]["pcap"]), source_ip, config.lab.vip_ip)
    if set(ingress_by_port) != set(PROBE_SOURCE_PORTS):
        raise AcceptanceFailure("TC03 did not capture switch ingress for every bounded probe")
    ingress = sum(ingress_by_port.values())
    egress = {
        backend.name:sum(_probe_traffic_counts(Path(capture_records[backend.name]["pcap"]), source_ip, None).values())
        for backend in config.backends
    }
    verify_tc03_runtime_observation(
        config, current, actual, dict(health), len(attempts), ingress, egress,
        sum(a["http_status"] == 200 for a in attempts),
        sum(a["http_status"] not in (None,200) for a in attempts),
    )
    return {
        "status":"PASS",
        "note":"Three bounded VIP requests timed out as expected; PASS is traffic denial, not HTTP success.",
        "baseline_health":baseline_health,
        "stopped_at":stopped_at,
        "health_events":events,
        "down_at":down_at,
        "drop_table_confirmed_at":confirmed_at,
        "explicit_drop_actions":192,
        "vip_attempts":attempts,
        "matching_client_ingress_packets":ingress,
        "matching_client_ingress_by_source_port":ingress_by_port,
        "matching_backend_egress_packets":egress,
        "captures":capture_records,
    }
