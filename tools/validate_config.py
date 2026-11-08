#!/usr/bin/env python3
"""Validate the single declarative configuration source for the MVP lab."""
from __future__ import annotations

import argparse
import ipaddress
from pathlib import Path
import sys

try:
    import yaml
except ImportError as error:  # pragma: no cover - environment-dependent
    raise SystemExit("BLOCKED: PyYAML is required; install requirements-dev.txt") from error

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"
EXPECTED_PORTS = {"c1": 1, "c2": 2, "c3": 3, "probe": 4, "s1": 5, "s2": 6, "s3": 7}
EXPECTED_TABLES = {
    "bucket_to_server",
    "reverse_nat",
    "backend_ips",
    "ipv4_forward_tbl",
}


def load(name: str) -> dict:
    with (CONFIG / name).open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"config/{name} must be a YAML mapping")
    return data


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate() -> None:
    addresses = load("addresses.yaml")["network"]
    ports = load("ports.yaml")["ports"]
    backends_doc = load("backends.yaml")
    buckets = load("buckets.yaml")
    contract = load("pipeline_contract.yaml")["pipeline"]
    topology = load("topology.yaml")["topology"]

    all_hosts = [*addresses["clients"], addresses["probe"], *addresses["backends"]]
    ips = [entry["ip"] for entry in all_hosts] + [addresses["vip"]["ip"]]
    macs = [entry["mac"].lower() for entry in all_hosts] + [addresses["vip"]["mac"].lower()]
    require(len(set(ips)) == len(ips), "IP addresses must be unique")
    require(len(set(macs)) == len(macs), "MAC addresses must be unique")
    subnet = ipaddress.ip_network(addresses["subnet"], strict=True)
    for address in ips:
        require(ipaddress.ip_address(address) in subnet, f"{address} is outside {subnet}")

    actual_ports = {entry["host"]: entry["number"] for entry in ports}
    require(actual_ports == EXPECTED_PORTS, "ports.yaml must match the fixed 1..7 host mapping")
    require(len({entry["number"] for entry in ports}) == len(ports), "switch ports must be unique")
    require(0 not in {entry["number"] for entry in ports}, "port 0 is reserved")
    require(topology["vlan"] is False, "MVP topology must not use VLAN")
    require(topology["static_arp_required"] is True, "MVP requires static ARP")

    require(contract["expected_tables"] == [
        "bucket_to_server", "reverse_nat", "backend_ips", "ipv4_forward_tbl"
    ], "P4Runtime table contract/order mismatch")
    require(set(contract["expected_tables"]) == EXPECTED_TABLES, "exactly four MVP tables required")
    require("backend_sources" in contract["forbidden_tables"], "backend_sources must stay forbidden")
    require(buckets["num_buckets"] == contract["num_buckets"] == 192, "NUM_BUCKETS must be 192")
    require(sum(buckets["initial_allocation"].values()) == 192, "allocation must cover 192 buckets")
    require(buckets.get("assignment_algorithm") == "round_robin", "bucket assignment must be deterministic round_robin")
    require(buckets.get("backend_order") == ["s1", "s2", "s3"], "bucket backend order must stay s1/s2/s3")

    service = backends_doc["service"]
    require(service["vip"] == contract["vip"] == addresses["vip"]["ip"], "VIP mismatch")
    require(service["vip_port"] == contract["vip_port"] == 80, "VIP port mismatch")
    require(service["backend_data_port"] == contract["backend_data_port"] == 8080, "data port mismatch")
    expected_backend_ips = {entry["ip"] for entry in addresses["backends"]}
    seen_names: set[str] = set()
    for backend in backends_doc["backends"]:
        name = backend["name"]
        require(name not in seen_names, f"duplicate backend {name}")
        seen_names.add(name)
        require(backend["dip"] in expected_backend_ips, f"unknown backend DIP {backend['dip']}")
        require(backend["ingress_port"] == EXPECTED_PORTS[name], f"wrong port for {name}")
        require(backend["weight"] > 0, f"weight for {name} must be positive")
    require(set(buckets["initial_allocation"]) == seen_names, "bucket allocation must name every backend")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quiet", action="store_true")
    parser.parse_args()
    try:
        validate()
    except (KeyError, TypeError, ValueError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print("PASS: configuration is internally consistent with the four-table MVP contract")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
