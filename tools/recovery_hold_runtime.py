"""Controlled, bounded acceptance helper. No standalone CLI or implicit launch."""
from __future__ import annotations
import json
from pathlib import Path
import selectors
import subprocess
import sys
from controller.desired_state import bucket_assignments
from controller.recovery_pin import TCPFlow, build_pin_state

ROOT = Path(__file__).resolve().parents[1]

def exchange(proc, verb, token):
    proc.stdin.write(f"{verb} {token}\n")
    proc.stdin.flush()
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        if not selector.select(5.0):
            raise RuntimeError("protected TCP socket did not reply within five seconds")
        line = proc.stdout.readline()
    try:
        response = json.loads(line)
    except ValueError as error:
        raise RuntimeError("protected TCP socket returned no valid response") from error
    if response.get("token") != token:
        raise RuntimeError("protected TCP socket returned a different message")
    return response

def _check(event, record):
    if (event.get("backend"), event.get("client_port"), event.get("status"), event.get("socket_reconnects")) != (
        record["expected_survivor"], record["source_port"], 200, 0
    ):
        raise RuntimeError("protected socket unexpectedly changed backend, retried, or lost its request")

def stage_flows(network, config, baseline, failover, reconciler, held):
    from controller.recovery_pin import flow_bucket
    c1 = config.lab.by_name["c1"]
    addresses = {b.name: b.dip for b in config.backends}
    original, moved = bucket_assignments(baseline), bucket_assignments(failover)
    flows = []
    for survivor in ("s1", "s3"):
        for port in range(34000, 35000):
            flow = TCPFlow(c1.ip, port)
            bucket = flow_bucket(config, flow)
            if original[bucket] == addresses["s2"] and moved[bucket] == addresses[survivor]:
                flows.append((flow, survivor, bucket))
                break
        else:
            raise RuntimeError(f"test range cannot select a moved bucket currently mapped to {survivor}")
    state, pins = build_pin_state(config, baseline, failover, "s2", {"s1", "s3"}, tuple(f[0] for f in flows))
    proof = reconciler.reconcile(state)
    if proof.status.value != "confirmed":
        raise RuntimeError("protected pins not confirmed before admission of held sockets")
    records = []
    for flow, survivor, bucket in flows:
        proc = network.get("c1").popen(
            [sys.executable, "-I", str(ROOT / "tools/recovery_hold_client.py"),
             flow.src, str(flow.src_port), config.lab.vip_ip],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        held.append(proc)
        record = {"bucket": bucket, "source_port": flow.src_port, "expected_survivor": survivor,
                  "client_process_pid": proc.pid}
        event = exchange(proc, "GET", "before")
        _check(event, record)
        record["before"] = event
        records.append(record)
    return proof.actual, pins, records

def start_crossing(held, records):
    for proc, record in zip(held, records, strict=True):
        event = exchange(proc, "SPLIT", "crossing")
        if event.get("in_flight") is not True or event.get("prefix_acknowledged") is not True:
            raise RuntimeError("split request did not start before failback")
        record["in_flight_before_update"] = event

def finish_crossing(held, records):
    for proc, record in zip(held, records, strict=True):
        for verb, token in (("FINISH", "crossing"), ("GET", "after")):
            event = exchange(proc, verb, token)
            _check(event, record)
            record[token] = event
        before = record["before"].get("client_tcp_total_retrans")
        after = record["after"].get("client_tcp_total_retrans")
        if before is None or after is None:
            raise RuntimeError("client TCP_INFO retransmission counter unavailable")
        record["client_tcp_retransmission_delta"] = after - before
        if record["client_tcp_retransmission_delta"] != 0:
            raise RuntimeError("unexpected client TCP retransmission in protected failback window")

def close_flows(held):
    for proc in held:
        proc.stdin.write("CLOSE\n")
        proc.stdin.flush()
        if proc.wait(timeout=5) != 0:
            raise RuntimeError("protected client could not confirm socket close")

def cleanup_flows(held, errors):
    for proc in held:
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception as error:
                errors.append(f"protected client cleanup: {error}")
        for stream in (proc.stdin, proc.stdout):
            if stream and not stream.closed:
                stream.close()
