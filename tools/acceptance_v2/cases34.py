#!/usr/bin/env python3
"""Offline plan and evidence gates for TC03 / TC04. Never starts lab or sends traffic."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, replace
import ipaddress
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from controller.config import Backend, ControllerConfig, load_controller_config
from controller.desired_state import (
    BACKEND_IPS_TABLE, BUCKET_TABLE, FORWARD_TABLE, REVERSE_NAT_TABLE,
    build_desired_state, bucket_assignments, reassign_failed_buckets,
)
from controller.journal import Journal
from controller.models import DesiredState, PipelineIdentity, ReconciliationStatus, TableEntry, UpdateType
from controller.p4info import P4InfoResolver
from controller.reconciler import Reconciler
from topology.config import HostSpec

S4 = HostSpec("s4", "10.0.0.14", "02:00:00:00:00:14", 8, "backend")


def _require(predicate: bool, message: str) -> None:
    if not predicate:
        raise ValueError(message)


def _with_entries(state: DesiredState, entries: tuple[TableEntry, ...]) -> DesiredState:
    result = DesiredState(state.entries + entries)
    Reconciler._index(result)
    return result


def _bucket_row(state: DesiredState) -> dict[int, TableEntry]:
    return {entry.keys[0].value: entry for entry in state.by_table().get(BUCKET_TABLE, ())}


def _bucket_ids(config: ControllerConfig, state: DesiredState) -> dict[int, str | None]:
    Reconciler._index(state)
    assignments = bucket_assignments(state)
    _require(set(assignments) == set(range(config.bucket_count)), "readback must cover every bucket")
    return assignments


def plan_tc03(config: ControllerConfig, before: DesiredState) -> DesiredState:
    """Prepare explicit drop_default action in all 192 buckets, without editing other tables."""
    _bucket_ids(config, before)
    desired = reassign_failed_buckets(config, before, set())
    verify_tc03_switch_state(config, before, desired)
    return desired


def verify_tc03_switch_state(config: ControllerConfig, before: DesiredState, actual: DesiredState) -> None:
    _bucket_ids(config, actual)
    _require(
        all(entry.action.name == "MyIngress.drop_default" for entry in _bucket_row(actual).values()),
        "all 192 bucket actions must be explicit drop_default",
    )
    others_before = DesiredState(tuple(e for e in before.entries if e.table != BUCKET_TABLE))
    others_actual = DesiredState(tuple(e for e in actual.entries if e.table != BUCKET_TABLE))
    _require(Reconciler._matches(others_before, others_actual), "all-down must not touch other tables")


def verify_tc03_runtime_observation(
    config: ControllerConfig,
    before: DesiredState,
    actual: DesiredState,
    health_statuses: dict[str, list[int | None]],
    client_vip_attempts: int,
    matching_switch_ingress_packets: int,
    matching_backend_egress_by_name: dict[str, int],
    successful_vip_responses: int,
    wrong_vip_responses: int = 0,
) -> None:
    """Consume measured observations only; callers must independently capture the bounded lab run."""
    verify_tc03_switch_state(config, before, actual)
    names = set(config.backend_order)
    _require(set(health_statuses) == names, "missing per-backend health observations")
    _require(all(len(v) >= config.policy.down_threshold and
                 all(code != 200 for code in v[-config.policy.down_threshold:])
                 for v in health_statuses.values()), "not all health checks have reached DOWN threshold")
    _require(client_vip_attempts > 0 and matching_switch_ingress_packets > 0, "no attempted/observed VIP traffic")
    _require(set(matching_backend_egress_by_name) == names, "missing per-backend capture")
    _require(all(v == 0 for v in matching_backend_egress_by_name.values()), "VIP traffic leaked to a backend")
    _require(successful_vip_responses == 0 and wrong_vip_responses == 0,
             "expected silent denial, not an HTTP response or successful request")


@dataclass(frozen=True)
class ScaleOutPlan:
    expanded: ControllerConfig
    prerequisites: DesiredState
    activated: DesiredState
    moved_by_owner: dict[str, tuple[int, ...]]


def expanded_config(config: ControllerConfig) -> ControllerConfig:
    """Make a separate in-memory 8-port lab profile; never alter canonical G1a YAML."""
    host = S4
    _require(config.backend_order == ("s1", "s2", "s3") and config.bucket_count == 192,
             "TC04 needs the original 3-server/192-bucket topology")
    existing_ports = {h.port for h in config.lab.hosts}
    existing_names = {h.name for h in config.lab.hosts}
    existing_ips = {h.ip for h in config.lab.hosts}
    existing_macs = {h.mac for h in config.lab.hosts}
    _require(existing_ports == set(range(1, 8)), "original lab must occupy exactly ports 1..7")
    _require(host.name not in existing_names and host.port not in existing_ports
             and host.ip not in existing_ips | {config.lab.vip_ip}
             and host.mac not in existing_macs | {config.lab.vip_mac},
             "s4 host/IP/MAC/port must be unique")
    _require(ipaddress.ip_address(host.ip) in ipaddress.ip_network(config.lab.subnet), "s4 is outside lab subnet")
    return replace(
        config,
        lab=replace(config.lab, hosts=config.lab.hosts + (host,)),
        backends=config.backends + (Backend(host.name, host.ip, host.mac, host.port),),
        backend_order=config.backend_order + (host.name,),
        initial_allocation=tuple((name, 48) for name in config.backend_order + (host.name,)),
        allocation_algorithm="minimal_scale_out",
    )


def plan_tc04(config: ControllerConfig, observed: DesiredState) -> ScaleOutPlan:
    """Build separate infrastructure and activation commits; 16 moved per old backend."""
    expanded = expanded_config(config)
    existing = _bucket_ids(config, observed)
    _require(Reconciler._matches(observed, build_desired_state(config)),
             "TC04 requires confirmed healthy baseline, not an existing failure or stale state")
    template = build_desired_state(expanded)
    missing_infra = tuple(
        u.entry for u in Reconciler.plan_updates(template, observed)
        if u.entry.table != BUCKET_TABLE and u.type is UpdateType.INSERT
    )
    _require({e.table for e in missing_infra} == {BACKEND_IPS_TABLE, FORWARD_TABLE, REVERSE_NAT_TABLE}
             and len(missing_infra) == 3, "s4 needs exactly its IP, forwarding and reverse NAT entries")
    prerequisites = _with_entries(observed, missing_infra)
    moved_by_owner = {b.name: tuple(k for k, v in sorted(existing.items()) if v == b.dip)[-16:]
                      for b in config.backends}
    moved = {bucket for group in moved_by_owner.values() for bucket in group}
    _require(len(moved) == 48 and all(len(group) == 16 for group in moved_by_owner.values()), "invalid bucket moves")
    action_for_s4 = next(e.action for e in _bucket_row(template).values()
                         if e.action.params[0][1] == int(ipaddress.ip_address(S4.ip)))
    activated = DesiredState(tuple(
        replace(e, action=action_for_s4) if e.table == BUCKET_TABLE and e.keys[0].value in moved else e
        for e in prerequisites.entries
    ))
    _require(Counter(_bucket_ids(expanded, activated).values()) == Counter({b.dip: 48 for b in expanded.backends}),
             "scale-out bucket allocation must be 48/48/48/48")
    return ScaleOutPlan(expanded, prerequisites, activated, moved_by_owner)


def verify_tc04_activation_gate(
    config: ControllerConfig,
    plan: ScaleOutPlan,
    actual: DesiredState,
    health_statuses: list[int | None],
    s4_link_and_static_neighbours_verified: bool,
    s4_data_service_verified: bool,
    changed_buckets_safe_for_cutover: bool,
) -> None:
    """Gate allocating buckets; must be followed by activated-state readback and VIP/NAT capture."""
    _require(Reconciler._matches(actual, plan.prerequisites), "s4 prerequisite state was not read back exactly")
    _require(s4_link_and_static_neighbours_verified, "s4 link/static neighbours are incomplete")
    _require(s4_data_service_verified, "s4 data service was not verified")
    _require(len(health_statuses) >= config.policy.up_threshold and
             all(v == 200 for v in health_statuses[-config.policy.up_threshold:]), "s4 health did not reach UP threshold")
    _require(changed_buckets_safe_for_cutover, "existing flows in affected buckets must be pinned or drained")


def verify_tc04_post_cutover(
    plan: ScaleOutPlan, actual: DesiredState, successful_new_vip_flows_by_name: dict[str, int],
    reverse_nat_for_s4_verified: bool,
) -> None:
    _require(Reconciler._matches(actual, plan.activated), "readback not equal to the 48-bucket scale-out plan")
    _require(set(successful_new_vip_flows_by_name) == set(plan.expanded.backend_order) and
             all(n > 0 for n in successful_new_vip_flows_by_name.values()), "new VIP flow sample did not reach all 4 backends")
    _require(reverse_nat_for_s4_verified, "no s4 DNAT/reverse NAT evidence on the live path")


def _p4info_capacity(path: Path, state: DesiredState) -> dict[str, int]:
    """Verify source-compatible field/action contracts and capacities in the actual built artifact."""
    from google.protobuf import text_format
    from p4.config.v1 import p4info_pb2

    document = p4info_pb2.P4Info()
    text_format.Parse(path.read_text(encoding="utf-8"), document)
    P4InfoResolver.from_message(document)
    capacities = {t.preamble.name: t.size for t in document.tables}
    for name, entries in state.by_table().items():
        _require(len(entries) <= capacities[name], f"P4Info capacity exceeded on {name}")
    return capacities


def offline_report(p4info: Path, journal_root: Path) -> dict:
    """Verify plans end to end against fake transport; no BMv2 instance or sockets are used."""
    from tests.unit.fakes_controller import FakeTransport

    config = load_controller_config()
    baseline = build_desired_state(config)
    tc03 = plan_tc03(config, baseline)
    tc04 = plan_tc04(config, baseline)
    capacities = _p4info_capacity(p4info, tc04.activated)
    fake3, fake4 = FakeTransport(actual=baseline), FakeTransport(actual=baseline)
    fake3.pipeline_install_required = fake4.pipeline_install_required = False
    identity = PipelineIdentity(config.lab.device_id, "offline-p4info", "offline-json")
    r3 = Reconciler(fake3, Journal(journal_root / "tc03.jsonl"), identity, 1)
    r4 = Reconciler(fake4, Journal(journal_root / "tc04.jsonl"), identity, 1)
    result3 = r3.reconcile(tc03)
    _require(result3.status == ReconciliationStatus.CONFIRMED, "fake all-down reconciliation failed")
    verify_tc03_switch_state(config, baseline, result3.actual)
    pre4 = r4.reconcile(tc04.prerequisites)
    _require(pre4.status == ReconciliationStatus.CONFIRMED, "fake s4 prerequisite readback failed")
    verify_tc04_activation_gate(config, tc04, pre4.actual, [200,200,200], True, True, True)
    result4 = r4.reconcile(tc04.activated)
    _require(result4.status == ReconciliationStatus.CONFIRMED, "fake s4 activation reconciliation failed")
    _require(Reconciler._matches(result4.actual, tc04.activated), "fake final readback diverged")
    return {
        "mode": "offline fake P4Runtime; no data-plane measurements",
        "compiled_p4info_capacities": capacities,
        "tc03": {
            "offline_status": "PASS", "runtime_status": "NOT_RUN",
            "explicit_drop_actions": len(_bucket_row(result3.actual)),
            "other_table_writes": sum(u.entry.table != BUCKET_TABLE for u in fake3.updates),
            "edge_packets_observed": None, "vip_requests_attempted": None
        },
        "tc04": {
            "offline_status": "PASS", "runtime_status": "NOT_RUN",
            "s4": {"switch_port": S4.port, "ip": S4.ip},
            "confirmed_infrastructure_entries": len(pre4.actual.entries),
            "final_entries": len(result4.actual.entries),
            "prerequisite_writes": sum(u.entry.table != BUCKET_TABLE for u in fake4.updates),
            "bucket_modifies": sum(u.entry.table == BUCKET_TABLE for u in fake4.updates),
            "expected_bucket_counts": dict(Counter(_bucket_ids(tc04.expanded, result4.actual).values())),
            "moved_from": tc04.moved_by_owner, "live_flows_by_backend": None,
        },
    }


def main() -> int:
    import tempfile
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--p4info", type=Path, default=ROOT / "build/load_balancer.p4info.txt")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="lab-cases34-offline-") as tmp:
        print(json.dumps(offline_report(args.p4info, Path(tmp)), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
