#!/usr/bin/env python3
"""TC01: open-loop, capped HTTP workload for this Mininet lab only.

Standalone worker: run inside c1/c2/c3 via a trusted Mininet bench operator.
run_ladder(network) is the orchestrator entry, taking an already-verified Mininet object.
No URLs, arbitrary hosts, redirects, external deps, or privileged actions.
"""
import argparse
import asyncio
from collections import Counter
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

VIP = ("10.0.0.100", 80)
CLIENTS = ("10.0.0.1", "10.0.0.2", "10.0.0.3")
BACKENDS = ("s1", "s2", "s3")
RATES = tuple(range(1000, 10001, 1000))
WORKER_LIMIT = 256
MAX_JITTER_S = 0.100
TEST_SECONDS = 3
TIMEOUT_S = 1.5

def checked_client(index):
    if index not in range(3) or os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise ValueError("TC01 requires a non-host network namespace")
    expected = f"c{index+1}-eth0"
    if expected not in {name for _, name in socket.if_nameindex()}:
        raise ValueError("expected Mininet client interface missing")
    import fcntl
    import struct
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        packed = struct.pack("256s", expected.encode("ascii"))
        actual = socket.inet_ntoa(fcntl.ioctl(sock.fileno(), 0x8915, packed)[20:24])
    if actual != CLIENTS[index]:
        raise ValueError("unexpected lab source address")
    return actual

def samples(rate, index):
    if rate not in RATES or index not in range(3):
        raise ValueError("choose one approved staircase rate and lab client")
    return range(index, rate * TEST_SECONDS, 3)

async def fetch(src, sent):
    reader, writer = await asyncio.open_connection(*VIP, local_addr=(src, 0), limit=8192)
    try:
        writer.write(b"GET / HTTP/1.0\r\nHost: 10.0.0.100\r\nConnection: close\r\n\r\n")
        await writer.drain()
        sent()
        raw = await reader.readuntil(b"\r\n\r\n")
        lines = raw.split(b"\r\n")
        if lines[0].split()[1:2] != [b"200"]:
            return "http_error"
        h = dict((k.strip().lower(),v.strip()) for line in lines[1:] if b":" in line for k,v in [line.split(b":",1)])
        if h.get(b"x-backend-id") not in tuple(x.encode() for x in BACKENDS):
            return "bad_backend"
        n = int(h.get(b"content-length", b"-1"))
        if not 0 < n <= 4096:
            return "bad_response"
        payload = json.loads(await reader.readexactly(n))
        backend = h[b"x-backend-id"].decode("ascii")
        return backend if payload.get("backend") == backend else "bad_response"
    finally:
        writer.close()

async def worker(rate, index, start, issue=fetch, src=None):
    offsets = samples(rate, index)
    src = checked_client(index) if src is None else src
    if not -0.05 <= start - time.monotonic() <= 10:
        raise ValueError("invalid common start time")
    in_flight = set()
    results = Counter()
    lat_ms = []
    http_sent = 0

    def count_sent():
        nonlocal http_sent
        http_sent += 1

    async def one():
        t0 = time.monotonic()
        try:
            result = await asyncio.wait_for(issue(src,count_sent), TIMEOUT_S)
        except TimeoutError:
            result = "timeout"
        except (OSError, EOFError, asyncio.LimitOverrunError, ValueError, AttributeError):
            result = "transport_or_response_error"
        results[result] += 1
        if result in BACKENDS:
            lat_ms.append(round((time.monotonic()-t0)*1000, 3))
    for i in offsets:
        due = start + i / rate
        delay = due - time.monotonic()
        if delay > 0.001:
            await asyncio.sleep(delay)
        now = time.monotonic()
        # Do not replay missed requests in a later burst or exceed the stage window.
        if now >= start + TEST_SECONDS or now-due > MAX_JITTER_S or len(in_flight)>=WORKER_LIMIT:
            results["generator_miss"] += 1
            continue
        t = asyncio.create_task(one())
        in_flight.add(t)
        t.add_done_callback(in_flight.discard)
    if in_flight:
        await asyncio.gather(*in_flight)
    return {"client": index, "target_rps": rate, "planned": len(offsets), "counts": dict(results), "http_sent": http_sent, "lat_ms": lat_ms}

def summarize(rate, rows):
    if sorted(r["client"] for r in rows) != [0,1,2] or any(r["target_rps"]!=rate for r in rows):
        raise ValueError("result set does not match the 3 planned clients")
    planned = rate * TEST_SECONDS
    counts = Counter()
    for r in rows:
        if r["planned"] != len(samples(rate, r["client"])) or sum(r["counts"].values()) != r["planned"]:
            raise ValueError("request counters do not reconcile")
        counts.update(r["counts"])
    latency = sorted(x for r in rows for x in r["lat_ms"])
    success = sum(counts[x] for x in BACKENDS)
    if len(latency)!=success:
        raise ValueError("latency sample count does not match HTTP successes")
    attempted = planned-counts["generator_miss"]
    http_sent = sum(r["http_sent"] for r in rows)
    if not 0 <= success <= http_sent <= attempted:
        raise ValueError("HTTP sends do not reconcile")
    shares = {x: round(counts[x] * 100 / success, 2) for x in BACKENDS} if success else {}
    max_deviation = max((abs(counts[x] * 100 / success - 100/3) for x in BACKENDS), default=100.0) if success else None
    # Explicit criteria for this lab, not a production SLA.
    status = "NOT_REACHED" if http_sent < planned*.98 else (
        "PASS" if success >= planned*.999 and max_deviation is not None and max_deviation <= 10 else "FAIL")
    def pct(p):
        return latency[max(0,(len(latency)*p+99)//100-1)] if latency else None
    return {"target_rps":rate,"window_seconds":TEST_SECONDS, "planned":planned,
            "attempted":attempted,"http_sent":http_sent,"successful":success,
            "attempted_rps":round(attempted/TEST_SECONDS,2),
            "http_sent_rps":round(http_sent/TEST_SECONDS,2),
            "successful_per_stage_second":round(success/TEST_SECONDS,2),
            "successes_by_backend":{x:counts[x] for x in BACKENDS}, "backend_share_pct":shares,
            "max_share_deviation_pp":round(max_deviation,2) if max_deviation is not None else None,
            "failure_counts":{k:v for k,v in counts.items() if k not in BACKENDS},
            "p50_ms":pct(50),"p95_ms":pct(95),"p99_ms":pct(99),"status":status}

def run_ladder(network):
    """Use only after separate operator-approved bootstrap + 205-entry readback."""
    worker_path = Path(__file__).resolve()
    stages=[]
    for rate in RATES:
        start=time.monotonic()+3
        procs=[]
        try:
            for index in range(3):
                procs.append(network.get(f"c{index+1}").popen(
                    [sys.executable, "-I", str(worker_path), "--client",str(index),
                     "--rate", str(rate), "--start",repr(start)],
                    stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True))
            rows=[]
            for p in procs:
                stdout,stderr=p.communicate(timeout=12)
                if p.returncode:
                    raise RuntimeError(f"TC01 worker did not run: {stderr[:400]}")
                rows.append(json.loads(stdout))
            stages.append(summarize(rate, rows))
        except (RuntimeError, subprocess.TimeoutExpired, ValueError, OSError) as error:
            stages.append({"target_rps":rate, "status":"BLOCKED", "reason":str(error)[:500]})
            break
        finally:
            for p in procs:
                if p.poll() is None:
                    p.kill()
                    p.communicate()
        time.sleep(1)
    return {"schema":"p4-tc01-v1","stages":stages,
            "status":"PASS" if all(s["status"]=="PASS" for s in stages) else "NOT_ALL_STAGES_PASS"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--client",type=int,choices=range(3),required=True)
    p.add_argument("--rate",type=int,choices=RATES,required=True)
    p.add_argument("--start",type=float,required=True)
    a=p.parse_args()
    if not -0.05<=a.start-time.monotonic()<=10:
        p.error("supply a current lab-monotonic start")
    print(json.dumps(asyncio.run(worker(a.rate,a.client,a.start))))

if __name__=="__main__":
    main()
