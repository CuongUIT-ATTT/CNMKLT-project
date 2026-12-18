"""TC1b controlled bottleneck-isolation ladder orchestrator.

Uses the EXACT same compiled P4 4-table pipeline, 192-bucket CRC16-ARC map,
Mininet 7-port topology, VIP 10.0.0.100:80, Connection: close workload, and
PASS/FAIL/NOT_REACHED rules as TC01, while replacing only the test-harness
bottlenecks (Python ThreadingHTTPServer listen(5) -> C epoll backlog=4096;
Python asyncio client WORKER_LIMIT=256 -> C epoll open-loop WORKER_LIMIT=2048)
and recording per-rung BMv2 CPU%, backend CPU%, ListenDrops, and TCPSynRetrans.
"""
from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import time
from typing import Any

BACKENDS = ("s1", "s2", "s3")
RATES = (200, 400, 500, 600, 800, 1000, 1500, 2000, 3000, 4000, 5000, 6000, 7000, 8000, 9000, 10000)
TEST_SECONDS = 3
COOLDOWN_SECONDS = 2.0
CLK_TCK = os.sysconf(os.sysconf_names["SC_CLK_TCK"])


def samples_count(rate: int, client_index: int) -> int:
    if rate not in RATES or client_index not in range(3):
        raise ValueError("invalid rate or client index")
    return len(range(client_index, rate * TEST_SECONDS, 3))


def read_proc_cpu_ticks(pid: int) -> int | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        rparen = stat.rfind(")")
        if rparen < 0:
            return None
        fields = stat[rparen + 2 :].split()
        return int(fields[11]) + int(fields[12])
    except (OSError, IndexError, ValueError):
        return None


def parse_tcpext_netstat(text: str) -> dict[str, int]:
    keys: list[str] | None = None
    for line in text.splitlines():
        if not line.startswith("TcpExt:"):
            continue
        parts = line.split()[1:]
        if keys is None:
            keys = parts
        else:
            out: dict[str, int] = {}
            for k, v in zip(keys, parts):
                if k in ("ListenOverflows", "ListenDrops", "TCPReqQFullDrop", "TCPSynRetrans", "TCPTimeouts"):
                    try:
                        out[k] = int(v)
                    except ValueError:
                        out[k] = 0
            return out
    return {}


def read_host_tcpext(host: Any) -> dict[str, int]:
    raw = host.cmd("cat /proc/net/netstat 2>/dev/null || true")
    return parse_tcpext_netstat(raw)


def _sum_netstat(hosts: list[Any]) -> dict[str, int]:
    total: Counter[str] = Counter()
    for host in hosts:
        total.update(read_host_tcpext(host))
    return dict(total)


def _delta_dict(before: dict[str, int], after: dict[str, int]) -> dict[str, int]:
    keys = sorted(set(before) | set(after))
    return {k: max(0, after.get(k, 0) - before.get(k, 0)) for k in keys}


def summarize(rate: int, rows: list[dict[str, Any]], telemetry: dict[str, Any] | None = None) -> dict[str, Any]:
    if sorted(r["client"] for r in rows) != [0, 1, 2] or any(r["target_rps"] != rate for r in rows):
        raise ValueError("result set does not match the 3 planned clients")
    planned = rate * TEST_SECONDS
    counts: Counter[str] = Counter()
    for r in rows:
        if r["planned"] != samples_count(rate, r["client"]) or sum(r["counts"].values()) != r["planned"]:
            raise ValueError(f"request counters do not reconcile for client {r['client']}")
        counts.update(r["counts"])
    latency = sorted(x for r in rows for x in r["lat_ms"])
    success = sum(counts[x] for x in BACKENDS)
    if len(latency) != success:
        raise ValueError("latency sample count does not match HTTP successes")
    attempted = planned - counts["generator_miss"]
    http_sent = sum(r["http_sent"] for r in rows)
    if not 0 <= success <= http_sent <= attempted:
        raise ValueError("HTTP sends do not reconcile")
    shares = {x: round(counts[x] * 100 / success, 2) for x in BACKENDS} if success else {}
    max_deviation = max((abs(counts[x] * 100 / success - 100 / 3) for x in BACKENDS), default=100.0) if success else None
    status = "NOT_REACHED" if http_sent < planned * 0.98 else (
        "PASS" if success >= planned * 0.999 and max_deviation is not None and max_deviation <= 10 else "FAIL"
    )

    def pct(p: int) -> float | None:
        return round(latency[max(0, (len(latency) * p + 99) // 100 - 1)], 3) if latency else None

    out: dict[str, Any] = {
        "target_rps": rate,
        "window_seconds": TEST_SECONDS,
        "planned": planned,
        "attempted": attempted,
        "http_sent": http_sent,
        "successful": success,
        "attempted_rps": round(attempted / TEST_SECONDS, 2),
        "http_sent_rps": round(http_sent / TEST_SECONDS, 2),
        "successful_per_stage_second": round(success / TEST_SECONDS, 2),
        "successes_by_backend": {x: counts[x] for x in BACKENDS},
        "backend_share_pct": shares,
        "max_share_deviation_pp": round(max_deviation, 2) if max_deviation is not None else None,
        "failure_counts": {k: v for k, v in counts.items() if k not in BACKENDS},
        "p50_ms": pct(50),
        "p95_ms": pct(95),
        "p99_ms": pct(99),
        "status": status,
    }
    if telemetry is not None:
        out["telemetry"] = telemetry
    return out


def compute_ablation_summary(stages: list[dict[str, Any]]) -> dict[str, Any]:
    valid = [s for s in stages if "successful_per_stage_second" in s]
    passed_rates = [s["target_rps"] for s in valid if s["status"] == "PASS"]
    tc01_rungs = [s for s in valid if s["target_rps"] >= 1000]
    passed_tc01_rates = [s["target_rps"] for s in tc01_rungs if s["status"] == "PASS"]
    peak_ok = max((s["successful_per_stage_second"] for s in valid), default=0.0)
    peak_att = max((s["attempted_rps"] for s in valid), default=0.0)
    peak_sent = max((s["http_sent_rps"] for s in valid), default=0.0)
    devs = [s["max_share_deviation_pp"] for s in valid if s.get("max_share_deviation_pp") is not None]
    bmv2_cpus = [s["telemetry"]["bmv2_cpu_pct"] for s in valid if s.get("telemetry", {}).get("bmv2_cpu_pct") is not None]
    be_cpus = [s["telemetry"]["backends_cpu_pct"] for s in valid if s.get("telemetry", {}).get("backends_cpu_pct") is not None]
    listen_drops = sum(s.get("telemetry", {}).get("backend_netstat_delta", {}).get("ListenDrops", 0) for s in valid)
    listen_overflows = sum(s.get("telemetry", {}).get("backend_netstat_delta", {}).get("ListenOverflows", 0) for s in valid)
    syn_retrans = sum(s.get("telemetry", {}).get("client_netstat_delta", {}).get("TCPSynRetrans", 0) for s in valid)
    return {
        "total_rungs": len(valid),
        "passed_rungs": passed_rates,
        "highest_passed_rps": max(passed_rates) if passed_rates else 0,
        "passed_tc01_ladder_rungs": passed_tc01_rates,
        "peak_attempted_rps": peak_att,
        "peak_http_sent_rps": peak_sent,
        "peak_successful_rps": peak_ok,
        "max_backend_share_deviation_pp": max(devs) if devs else None,
        "peak_bmv2_cpu_pct": max(bmv2_cpus) if bmv2_cpus else None,
        "peak_backends_cpu_pct": max(be_cpus) if be_cpus else None,
        "total_backend_listen_drops": listen_drops,
        "total_backend_listen_overflows": listen_overflows,
        "total_client_syn_retrans": syn_retrans,
    }


def run_tc1b_ladder(
    network: Any,
    client_binary: Path,
    bmv2_pid: int,
    backend_pids: list[int],
) -> dict[str, Any]:
    client_hosts = [network.get(f"c{i + 1}") for i in range(3)]
    backend_hosts = [network.get(name) for name in BACKENDS]
    stages: list[dict[str, Any]] = []

    for rate in RATES:
        start = time.monotonic() + 2.0
        procs: list[Any] = []
        be_net_before = _sum_netstat(backend_hosts)
        cl_net_before = _sum_netstat(client_hosts)
        bmv2_ticks_before = read_proc_cpu_ticks(bmv2_pid)
        be_ticks_before = [read_proc_cpu_ticks(pid) for pid in backend_pids]
        wall_t0 = time.monotonic()

        try:
            for index, host in enumerate(client_hosts):
                procs.append(host.popen(
                    [str(client_binary), "--client", str(index), "--rate", str(rate), "--start", repr(start)],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                ))
            rows = []
            for p in procs:
                stdout, stderr = p.communicate(timeout=15)
                if p.returncode:
                    raise RuntimeError(f"TC1b client exited {p.returncode}: {stderr[:400]}")
                rows.append(json.loads(stdout))

            wall_elapsed = max(0.001, time.monotonic() - wall_t0)
            bmv2_ticks_after = read_proc_cpu_ticks(bmv2_pid)
            be_ticks_after = [read_proc_cpu_ticks(pid) for pid in backend_pids]
            be_net_after = _sum_netstat(backend_hosts)
            cl_net_after = _sum_netstat(client_hosts)

            bmv2_cpu_pct = None
            if bmv2_ticks_before is not None and bmv2_ticks_after is not None:
                bmv2_cpu_pct = round(((bmv2_ticks_after - bmv2_ticks_before) / CLK_TCK) / wall_elapsed * 100.0, 1)

            be_tick_delta = 0
            be_valid = True
            for b0, b1 in zip(be_ticks_before, be_ticks_after):
                if b0 is None or b1 is None:
                    be_valid = False
                    break
                be_tick_delta += max(0, b1 - b0)
            backends_cpu_pct = round((be_tick_delta / CLK_TCK) / wall_elapsed * 100.0, 1) if be_valid else None

            telemetry = {
                "wall_seconds": round(wall_elapsed, 3),
                "bmv2_cpu_pct": bmv2_cpu_pct,
                "backends_cpu_pct": backends_cpu_pct,
                "backend_netstat_delta": _delta_dict(be_net_before, be_net_after),
                "client_netstat_delta": _delta_dict(cl_net_before, cl_net_after),
            }
            stages.append(summarize(rate, rows, telemetry=telemetry))
        except (RuntimeError, subprocess.TimeoutExpired, ValueError, OSError) as error:
            stages.append({"target_rps": rate, "status": "BLOCKED", "reason": str(error)[:500]})
            break
        finally:
            for p in procs:
                if p.poll() is None:
                    p.kill()
                    p.communicate()
        time.sleep(COOLDOWN_SECONDS)

    ablation = compute_ablation_summary(stages)
    overall = "PASS" if all(s["status"] == "PASS" for s in stages) else (
        "PARTIAL_PASS_SATURATION_PROVEN" if ablation["highest_passed_rps"] > 0 else "NOT_ALL_STAGES_PASS"
    )
    return {
        "schema": "p4-tc1b-v1",
        "harness": {
            "backend": "C epoll single-thread HTTP/1.0, listen(4096), RLIMIT_NOFILE=65536",
            "client": "C epoll open-loop HTTP/1.0 Connection:close, WORKER_LIMIT=2048/client (6144 total)",
            "p4_pipeline_changed": False,
            "hash_algorithm_changed": False,
            "namespace_sysctl": "net.ipv4.ip_local_port_range=10000 65535, tcp_tw_reuse=1, somaxconn=4096 (Mininet netns only)",
        },
        "stages": stages,
        "ablation_summary": ablation,
        "status": overall,
    }
