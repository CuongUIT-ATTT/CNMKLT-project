"""Load G1b controller policy and immutable lab configuration."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from topology.config import LabConfig, load_lab_config

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"


@dataclass(frozen=True)
class Backend:
    name: str
    dip: str
    mac: str
    ingress_port: int


@dataclass(frozen=True)
class ControllerPolicy:
    probe_host: str
    health_path: str
    interval_ms: int
    timeout_ms: int
    down_threshold: int
    up_threshold: int
    transition_cooldown_ms: int
    reconcile_retries: int


@dataclass(frozen=True)
class ControllerConfig:
    lab: LabConfig
    backends: tuple[Backend, ...]
    bucket_count: int
    backend_order: tuple[str, ...]
    allocation_algorithm: str
    initial_allocation: tuple[tuple[str, int], ...]
    policy: ControllerPolicy


def _load_yaml(name: str) -> dict[str, Any]:
    document = yaml.safe_load((CONFIG_DIR / name).read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError(f"config/{name} must be a mapping")
    return document


def load_controller_config() -> ControllerConfig:
    lab = load_lab_config()
    backend_document = _load_yaml("backends.yaml")
    buckets = _load_yaml("buckets.yaml")
    policy_document = _load_yaml("controller.yaml")["controller"]

    backends = tuple(
        Backend(
            name=str(item["name"]),
            dip=str(item["dip"]),
            mac=str(item["mac"]).lower(),
            ingress_port=int(item["ingress_port"]),
        )
        for item in backend_document["backends"]
    )
    backend_order = tuple(str(name) for name in buckets["backend_order"])
    if tuple(backend.name for backend in backends) != backend_order:
        raise ValueError("buckets.yaml backend_order must match configured backend order")
    if buckets["assignment_algorithm"] != "round_robin":
        raise ValueError("only deterministic round_robin bucket assignment is supported")
    if int(buckets["num_buckets"]) != 192:
        raise ValueError("G1b requires exactly 192 buckets")
    allocation = buckets["initial_allocation"]
    if not isinstance(allocation, dict) or set(allocation) != set(backend_order):
        raise ValueError("initial allocation must name every configured backend exactly once")
    if any(type(value) is not int or value < 0 for value in allocation.values()):
        raise ValueError("initial allocation values must be non-negative integers")
    if sum(allocation.values()) != 192:
        raise ValueError("initial allocation must cover 192 buckets")
    expected = {name: 192 // len(backend_order) for name in backend_order}
    if 192 % len(backend_order):
        raise ValueError("round_robin requires an exactly divisible bucket count")
    if allocation != expected:
        raise ValueError("initial allocation must match the supported round_robin policy")

    policy = ControllerPolicy(
        probe_host=str(policy_document["probe_host"]),
        health_path=str(policy_document["health_path"]),
        interval_ms=int(policy_document["interval_ms"]),
        timeout_ms=int(policy_document["timeout_ms"]),
        down_threshold=int(policy_document["down_threshold"]),
        up_threshold=int(policy_document["up_threshold"]),
        transition_cooldown_ms=int(policy_document["transition_cooldown_ms"]),
        reconcile_retries=int(policy_document["reconcile_retries"]),
    )
    if policy.probe_host != "probe" or policy.health_path != "/health":
        raise ValueError("health policy must use the fixed probe host and /health endpoint")
    if min(policy.interval_ms, policy.timeout_ms, policy.down_threshold, policy.up_threshold, policy.transition_cooldown_ms, policy.reconcile_retries) <= 0:
        raise ValueError("controller policy values must be positive")
    return ControllerConfig(
        lab=lab,
        backends=backends,
        bucket_count=int(buckets["num_buckets"]),
        backend_order=backend_order,
        allocation_algorithm=str(buckets["assignment_algorithm"]),
        initial_allocation=tuple((name, allocation[name]) for name in backend_order),
        policy=policy,
    )
