"""Exact protected-flow overlay for the isolated Case 2 failback test."""
from __future__ import annotations
from dataclasses import dataclass
import ipaddress
import struct
from controller.config import ControllerConfig
from controller.desired_state import BUCKET_TABLE, bucket_assignments, reintegrate_recovered_backend
from controller.models import ActionCall, DesiredState, TableEntry, TableKey

PIN_TABLE = "MyIngress.flow_pin"
PIN_SIZE = 4096

@dataclass(frozen=True)
class TCPFlow:
    src: str
    src_port: int

def crc16_arc(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc

def flow_bucket(config: ControllerConfig, flow: TCPFlow) -> int:
    if flow.src not in {h.ip for h in config.lab.hosts if h.role == "client"}:
        raise ValueError("pin source must be a known lab client")
    if not 1 <= flow.src_port <= 65535:
        raise ValueError("invalid source port")
    packed = struct.pack("!4s4sBHH", ipaddress.IPv4Address(flow.src).packed,
                         ipaddress.IPv4Address(config.lab.vip_ip).packed, 6, flow.src_port, 80)
    return crc16_arc(packed) % config.bucket_count

def _with_pins(base: DesiredState, pins: tuple[TableEntry, ...]) -> DesiredState:
    return DesiredState(tuple(e for e in base.entries if e.table != PIN_TABLE) + pins)

def _pins(state: DesiredState) -> tuple[TableEntry, ...]:
    return state.by_table().get(PIN_TABLE, ())

def _keys(entries: tuple[TableEntry, ...]) -> set:
    return {e.canonical_key() for e in entries}

def build_pin_state(config: ControllerConfig, baseline: DesiredState, remapped: DesiredState,
                    recovered_backend: str, survivors: set[str],
                    protected_flows: tuple[TCPFlow, ...]) -> tuple[DesiredState, tuple[TableEntry, ...]]:
    """Register the entire controlled held-flow cohort BEFORE allowing those sockets to connect."""
    if _pins(remapped) or _pins(baseline):
        raise ValueError("pin stage requires a fresh unpinned failover snapshot")
    if not 1 <= len(protected_flows) <= PIN_SIZE or len(set(protected_flows)) != len(protected_flows):
        raise ValueError("must pass a nonempty, unique, capacity-bounded protected cohort")
    known = {b.name: b for b in config.backends}
    if recovered_backend not in known or recovered_backend in survivors or not survivors or survivors - known.keys():
        raise ValueError("invalid recovered and survivor sets")
    recovered_dip = known[recovered_backend].dip
    source = bucket_assignments(baseline)
    current = bucket_assignments(remapped)
    entries = {e.keys[0].value: e for e in remapped.by_table().get(BUCKET_TABLE, ())}
    healthy_dips = {known[n].dip for n in survivors}
    vip = int(ipaddress.IPv4Address(config.lab.vip_ip))
    pins = []
    for flow in protected_flows:
        bucket = flow_bucket(config, flow)
        if source.get(bucket) != recovered_dip or current.get(bucket) not in healthy_dips:
            raise ValueError("each protected tuple must use a moved bucket currently on a known survivor")
        pins.append(TableEntry(PIN_TABLE, (
            TableKey("hdr.ipv4.srcAddr", int(ipaddress.IPv4Address(flow.src)), 32, "EXACT"),
            TableKey("hdr.ipv4.dstAddr", vip, 32, "EXACT"),
            TableKey("hdr.ipv4.protocol", 6, 8, "EXACT"),
            TableKey("hdr.tcp.srcPort", flow.src_port, 16, "EXACT"),
            TableKey("hdr.tcp.dstPort", 80, 16, "EXACT"),
        ), ActionCall("MyIngress.record_flow_pin", entries[bucket].action.params)))
    return _with_pins(remapped, tuple(pins)), tuple(pins)

def safe_failback_state(config: ControllerConfig, baseline: DesiredState, pinned_readback: DesiredState,
                        recovered_backend: str, expected_pins: tuple[TableEntry, ...],
                        *, recovered_health_confirmed: bool) -> DesiredState:
    """Defer failback unless the recovered server and complete pin readback are confirmed."""
    actual = _pins(pinned_readback)
    if not recovered_health_confirmed:
        raise ValueError("failback held: recovered server health is not confirmed")
    if (not expected_pins or len(actual) != len(expected_pins)
            or _keys(actual) != _keys(expected_pins)
            or any(e.table != PIN_TABLE for e in expected_pins)):
        raise ValueError("failback held: protected pin readback differs from complete registration")
    clean = _with_pins(pinned_readback, ())
    desired = reintegrate_recovered_backend(config, baseline, clean, recovered_backend)
    return _with_pins(desired, actual)

def release_closed_pins(state: DesiredState, expected_pins: tuple[TableEntry, ...],
                        *, held_sockets_confirmed_closed: bool) -> DesiredState:
    actual = _pins(state)
    if not held_sockets_confirmed_closed or len(actual) != len(expected_pins) or _keys(actual) != _keys(expected_pins):
        raise ValueError("pin release held: closed sockets and exact cohort must be confirmed")
    return _with_pins(state, ())
