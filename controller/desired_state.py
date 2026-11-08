"""Build the only P4Runtime state that G1b is allowed to own."""
from __future__ import annotations

import ipaddress
from collections.abc import Iterable

from controller.config import Backend, ControllerConfig
from controller.models import ActionCall, DesiredState, TableEntry, TableKey

BUCKET_TABLE = "MyIngress.bucket_to_server"
REVERSE_NAT_TABLE = "MyIngress.reverse_nat"
BACKEND_IPS_TABLE = "MyIngress.backend_ips"
FORWARD_TABLE = "MyIngress.ipv4_forward_tbl"
MANAGED_TABLES = (BACKEND_IPS_TABLE, FORWARD_TABLE, REVERSE_NAT_TABLE, BUCKET_TABLE)


def _integer(value: str) -> int:
    return int(ipaddress.ip_address(value))


def _mac(value: str) -> int:
    return int(value.replace(":", ""), 16)


def _bucket_entry(bucket: int, backend: Backend | None) -> TableEntry:
    key = TableKey("meta.bucket", bucket, 32, "EXACT")
    if backend is None:
        return TableEntry(BUCKET_TABLE, (key,), ActionCall("MyIngress.drop_default"))
    return TableEntry(
        BUCKET_TABLE,
        (key,),
        ActionCall(
            "MyIngress.set_server",
            (("dip", _integer(backend.dip), 32), ("dmac", _mac(backend.mac), 48), ("port", backend.ingress_port, 9)),
        ),
    )


def _backend_entries(backends: Iterable[Backend], vip_mac: str) -> tuple[TableEntry, ...]:
    backend_list = tuple(backends)
    entries = [
        TableEntry(
            BACKEND_IPS_TABLE,
            (TableKey("hdr.ipv4.dstAddr", _integer(backend.dip), 32, "EXACT"),),
            ActionCall("MyIngress.mark_backend_ip"),
        )
        for backend in backend_list
    ]
    entries.extend(
        TableEntry(
            REVERSE_NAT_TABLE,
            (
                TableKey("std.ingress_port", backend.ingress_port, 9, "EXACT"),
                TableKey("hdr.ipv4.srcAddr", _integer(backend.dip), 32, "EXACT"),
                TableKey("hdr.tcp.srcPort", 8080, 16, "EXACT"),
            ),
            ActionCall("MyIngress.restore_vip", (("vip_mac", _mac(vip_mac), 48),)),
        )
        for backend in backend_list
    )
    return tuple(entries)


def build_desired_state(config: ControllerConfig) -> DesiredState:
    """Create the initial 205-entry state in stable, readback-comparable order."""
    entries = list(_backend_entries(config.backends, config.lab.vip_mac))
    for host in sorted(config.lab.hosts, key=lambda item: item.port):
        entries.append(
            TableEntry(
                FORWARD_TABLE,
                (TableKey("hdr.ipv4.dstAddr", _integer(host.ip), 32, "LPM", 32),),
                ActionCall("MyIngress.forward_ipv4", (("dmac", _mac(host.mac), 48), ("port", host.port, 9))),
            )
        )
    for bucket in range(config.bucket_count):
        entries.append(_bucket_entry(bucket, config.backends[bucket % len(config.backends)]))
    return DesiredState(tuple(entries))


def reassign_failed_buckets(config: ControllerConfig, current: DesiredState, up_backends: set[str]) -> DesiredState:
    """Rewrite only buckets pointing at DOWN backends; never auto-rebalance UP ones."""
    unknown = up_backends - set(config.backend_order)
    if unknown:
        raise ValueError(f"unknown healthy backends: {sorted(unknown)}")
    healthy = [backend for backend in config.backends if backend.name in up_backends]
    rebuilt: list[TableEntry] = []
    cursor = 0
    for entry in current.entries:
        if entry.table != BUCKET_TABLE:
            rebuilt.append(entry)
            continue
        assignment = bucket_assignments(DesiredState((entry,)))[entry.keys[0].value]
        if assignment is None or assignment not in {backend.dip for backend in healthy}:
            rebuilt.append(_bucket_entry(entry.keys[0].value, healthy[cursor % len(healthy)] if healthy else None))
            cursor += 1
        else:
            rebuilt.append(entry)
    if set(bucket_assignments(DesiredState(tuple(rebuilt)))) != set(range(config.bucket_count)):
        raise ValueError("current state does not cover all 192 buckets")
    return DesiredState(tuple(rebuilt))


def build_down_state(config: ControllerConfig, current: DesiredState, up_backends: set[str]) -> DesiredState:
    """Compatibility alias naming the health-triggered state transition."""
    return reassign_failed_buckets(config, current, up_backends)


def reintegrate_recovered_backend(
    config: ControllerConfig,
    baseline: DesiredState,
    current: DesiredState,
    recovered_backend: str,
) -> DesiredState:
    """Explicitly restore only one backend's original buckets after recovery.

    Health recovery itself never calls this function. The caller must record a
    separate operator-selected reintegration event after a confirmed UP state.
    """
    backends = {backend.name: backend for backend in config.backends}
    if recovered_backend not in backends:
        raise ValueError(f"unknown recovered backend: {recovered_backend}")
    expected_buckets = set(range(config.bucket_count))
    baseline_buckets = bucket_assignments(baseline)
    current_buckets = bucket_assignments(current)
    if set(baseline_buckets) != expected_buckets or set(current_buckets) != expected_buckets:
        raise ValueError("baseline and current state must cover all 192 buckets")
    baseline_other = [entry for entry in baseline.entries if entry.table != BUCKET_TABLE]
    current_other = [entry for entry in current.entries if entry.table != BUCKET_TABLE]
    if sorted(entry.canonical_key() for entry in baseline_other) != sorted(entry.canonical_key() for entry in current_other):
        raise ValueError("controlled reintegration cannot alter non-bucket state")
    recovered_dip = backends[recovered_backend].dip
    baseline_entries = {
        entry.keys[0].value: entry
        for entry in baseline.entries
        if entry.table == BUCKET_TABLE
    }
    current_entries = {
        entry.keys[0].value: entry
        for entry in current.entries
        if entry.table == BUCKET_TABLE
    }
    if len(baseline_entries) != config.bucket_count or len(current_entries) != config.bucket_count:
        raise ValueError("baseline and current state must contain one entry per bucket")
    result: list[TableEntry] = []
    for entry in current.entries:
        if entry.table != BUCKET_TABLE:
            result.append(entry)
            continue
        bucket = entry.keys[0].value
        baseline_entry = baseline_entries[bucket]
        if baseline_buckets[bucket] == recovered_dip:
            result.append(baseline_entry)
        elif entry.canonical_key() != baseline_entry.canonical_key():
            raise ValueError("controlled reintegration cannot change another backend's historical bucket")
        else:
            result.append(entry)
    return DesiredState(tuple(result))


def bucket_assignments(state: DesiredState) -> dict[int, str | None]:
    result: dict[int, str | None] = {}
    for entry in state.entries:
        if entry.table != BUCKET_TABLE:
            continue
        bucket = entry.keys[0].value
        params = dict((name, value) for name, value, _width in entry.action.params)
        result[bucket] = str(ipaddress.ip_address(params["dip"])) if entry.action.name.endswith("set_server") else None
    return result
