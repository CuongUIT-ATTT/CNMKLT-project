"""TC04 runtime worker for a separately authorized, fresh eight-port Mininet lab."""
from __future__ import annotations

from collections import Counter
import ipaddress
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any

from controller.config import ControllerConfig
from controller.models import DesiredState, ReconciliationStatus
from controller.reconciler import Reconciler
from run_g1a_runtime_acceptance import AcceptanceFailure, wait_for_http
from run_g1b_runtime_acceptance import _start_capture, _stop_capture
from run_g2_runtime_acceptance import _drain_captures, utc_now
from tools.acceptance_v2.cases34 import (
    S4, plan_tc04, verify_tc04_activation_gate, verify_tc04_post_cutover,
)

ROOT = Path(__file__).resolve().parents[2]
CLIENTS = ("c1", "c2", "c3")
HTTP_STATUS = re.compile(r"^\s*HTTP/[0-9.]+\s+(\d{3})\b", re.MULTILINE)
BACKEND_HEADER = re.compile(r"^X-Backend-Id:\s*(s[1-4])\s*$", re.IGNORECASE | re.MULTILINE)


def _require_confirmed(result: Any, message: str) -> DesiredState:
    if result.status is not ReconciliationStatus.CONFIRMED:
        raise AcceptanceFailure(f"{message}: {result.reason}")
    return result.actual


def _start_s4_owned(host: Any, artifact_dir: Path, owned_services: list, service_pids: list[str]) -> None:
    """S4 is deliberately not added to historical shared-PID shell scripts."""
    if host.name != S4.name:
        raise AcceptanceFailure("owned s4 startup requested on wrong namespace")
    apps = {
        "data": [str(ROOT / "services/backend_data/app.py"), "--host", S4.ip,
                 "--port", "8080", "--backend-id", S4.name],
        "health": [str(ROOT / "services/health_endpoint/app.py"), "--host", S4.ip,
                   "--port", "80", "--data-host", S4.ip, "--data-port", "8080"],
    }
    for role, argv in apps.items():
        with (artifact_dir / f"s4-{role}.log").open("xb") as stream:
            process = host.popen(
                [sys.executable, "-I", *argv],
                stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
            )
        owned_services.append(process)
        service_pids.append(str(process.pid))
        if process.poll() is not None:
            raise AcceptanceFailure(f"s4 {role} startup exited; inspect its scoped log")


def stop_s4_owned(owned_services: list, errors: list[str]) -> None:
    """Stop only processes represented by Popen handles granted to this run."""
    for process in reversed(owned_services):
        try:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)
        except Exception as exc:
            errors.append(f"owned s4 child cleanup failed: {exc}")


def _http(host: Any, target: str, *, local_port: int | None = None, health: bool = False) -> dict[str, Any]:
    local = f"--local-port {int(local_port)} " if local_port else ""
    path = "health" if health else ""
    output = host.cmd(
        f"curl -4 --noproxy '*' -sS -D - -o /dev/null {local}--connect-timeout 0.55 "
        f"--max-time 1.2 -H 'Connection: close' http://{target}/{path} 2>&1 "
        f"; printf '\\nTC04_CURL_STATUS=%d\\n' \"$?\""
    )
    exit_code = re.search(r"\bTC04_CURL_STATUS=(\d+)\s*$", output)
    status = HTTP_STATUS.search(output)
    backend = BACKEND_HEADER.search(output)
    return {
        "at": utc_now(),
        "curl_exit": int(exit_code[1]) if exit_code else None,
        "http": int(status[1]) if status else None,
        "backend": backend[1].lower() if backend else None,
    }


def _fresh_flows(network: Any, config: ControllerConfig, start: int, per_client: int) -> list[dict[str, Any]]:
    results = []
    for i,name in enumerate(CLIENTS):
        for ordinal in range(per_client):
            source_port = start + i * 100 + ordinal
            data = _http(network.get(name), config.lab.vip_ip, local_port=source_port)
            results.append({"client": name, "client_ip": config.lab.by_name[name].ip, "source_port": source_port, **data})
            if data["curl_exit"] != 0 or data["http"] != 200 or data["backend"] not in config.backend_order:
                raise AcceptanceFailure(f"TC04 fresh VIP probe {name}:{source_port} failed: {data}")
    return results


def _active_vip_or_backend_sockets(network: Any, config: ControllerConfig) -> dict[str, list[str]]:
    active = {}
    for name in (*CLIENTS, *config.backend_order):
        output = network.get(name).cmd("ss -Htan 2>&1; printf '\\nTC04_SS_STATUS=%d\\n' \"$?\"")
        if not re.search(r"TC04_SS_STATUS=0\s*$",output):
            raise AcceptanceFailure(f"cannot verify drained sockets in {name}")
        matches = []
        for line in output.splitlines():
            fields = line.split()
            if len(fields) < 5 or fields[0] in {"TIME-WAIT", "LISTEN", "CLOSED"}:
                continue
            local, peer = fields[3:5]
            if (name in CLIENTS and peer == f"{config.lab.vip_ip}:80") or (
                name in config.backend_order and local.endswith(":8080")
            ):
                matches.append(line)
        if matches:
            active[name]=matches
    return active


def _nat_pair(vip: str, vip_mac: str, representative: dict, records: dict) -> dict:
    """Correlate the same 5-tuple across client-side and s4-side captures."""
    from scapy.all import Ether, IP, TCP, PcapReader  # type: ignore[import-not-found]
    source, port = representative["client_ip"], representative["source_port"]
    known_tuples = {}
    observed_macs = {}
    for name in (representative["client"], S4.name):
        values, macs = set(), set()
        with PcapReader(records[name]["pcap"]) as handle:
            for p in handle:
                if IP in p and TCP in p and Ether in p:
                    t = (p[IP].src, p[TCP].sport, p[IP].dst, p[TCP].dport)
                    values.add(t)
                    macs.add((t,p[Ether].src.lower(),p[Ether].dst.lower()))
        known_tuples[name], observed_macs[name] = values, macs
    cf=(source,port,vip,80)
    cb=(vip,80,source,port)
    sf=(source,port,S4.ip,8080)
    sb=(S4.ip,8080,source,port)
    c1_name=representative["client"]
    checks={
        "client_forward":cf in known_tuples[c1_name],
        "client_reverse_vip":any(t==cb and src==vip_mac for t,src,_ in observed_macs[c1_name]),
        "s4_dnat":any(t==sf and dst==S4.mac for t,_,dst in observed_macs[S4.name]),
        "s4_reply":sb in known_tuples[S4.name],
    }
    if not all(checks.values()):
        raise AcceptanceFailure(f"TC04 same-flow NAT capture mismatch: {checks}")
    return {"client":c1_name, "tuples":[cf,sf,sb,cb], "checks":checks}


def run_tc04(
    network: Any, base: ControllerConfig, expanded: ControllerConfig, baseline: DesiredState,
    reconciler: Reconciler, artifact_dir: Path, captures: list, capture_pids: list[int],
    owned_services: list, service_pids: list[str],
) -> dict[str, Any]:
    """Caller has verified an isolated topology, root receipt and baseline readback."""
    plan = plan_tc04(base,baseline)
    if expanded != plan.expanded or captures or owned_services:
        raise AcceptanceFailure("TC04 expected fresh verified expanded profile")
    baseline_sample = _fresh_flows(network,base,32600,6)
    if set(event["backend"] for event in baseline_sample) != set(base.backend_order):
        raise AcceptanceFailure("TC04 baseline did not reach all three original backends")

    prereq = _require_confirmed(reconciler.reconcile(plan.prerequisites), "s4 prerequisites")
    s4_host = network.get(S4.name)
    _start_s4_owned(s4_host,artifact_dir,owned_services,service_pids)
    # Check that even the direct local safety smoke is served by the correct, owned data instance.
    wait_for_http(s4_host,f"http://{S4.ip}/health",200)
    direct = _http(s4_host,f"{S4.ip}:8080")
    health_codes = []
    for _ in range(base.policy.up_threshold):
        row = _http(network.get(base.policy.probe_host),S4.ip,health=True)
        health_codes.append(row["http"] if row["curl_exit"] == 0 else None)
        time.sleep(base.policy.interval_ms / 1000)
    # The fresh lab has no other traffic generators. Baseline curls were one-shot
    # with Connection: close. Verify no affected established sockets before cutover.
    active = _active_vip_or_backend_sockets(network,expanded)
    verify_tc04_activation_gate(base,plan,prereq,health_codes,True,
        direct["curl_exit"]==0 and direct["http"]==200 and direct["backend"]==S4.name,not active)
    actual = _require_confirmed(reconciler.reconcile(plan.activated),"s4 activation")

    records = {}
    names = (*CLIENTS,S4.name)
    for name in names:
        pair = _start_capture(f"{expanded.lab.switch_name}-eth{expanded.lab.by_name[name].port}",artifact_dir/"tc04-post")
        captures.append(pair)
        capture_pids.append(pair[0].pid)
    flows = _fresh_flows(network,expanded,33200,16)
    _drain_captures()
    for name in names:
        records[name] = _stop_capture(*captures[0])
        captures.pop(0)
    representative = next((row for row in flows if row["backend"] == S4.name),None)
    if representative is None:
        raise AcceptanceFailure("no new flow selected s4")
    nat = _nat_pair(expanded.lab.vip_ip,expanded.lab.vip_mac,representative,records)
    counts = dict(Counter(event["backend"] for event in flows))
    latest = reconciler.transport.read_managed_state()
    verify_tc04_post_cutover(plan,latest,counts,True)
    if not Reconciler._matches(actual,latest):
        raise AcceptanceFailure("TC04 readback changed after sampling")
    return {
        "status":"PASS", "mode":"bounded Mininet/BMv2 lab with unadvertised spare port 8",
        "s4":S4.__dict__, "baseline_vip_flows":baseline_sample, "prerequisites_readback_entries":len(prereq.entries),
        "s4_health_codes":health_codes, "s4_data":direct, "drained_sockets_before_switch":active,
        "changed_buckets":48, "unchanged_buckets":144, "moved_by_owner":plan.moved_by_owner,
        "final_readback_entries":len(latest.entries), "fresh_vip_flows_by_backend":counts,
        "same_flow_nat_proof":nat, "captures":records,
        "limitation":"Drained isolated cutover only, not proof of hitless scale-out with concurrent production sessions.",
    }
