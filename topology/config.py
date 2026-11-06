"""Shared configuration loader and invariants for the controlled G1a topology."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
EXPECTED_PORTS = {"c1": 1, "c2": 2, "c3": 3, "probe": 4, "s1": 5, "s2": 6, "s3": 7}


@dataclass(frozen=True)
class HostSpec:
    name: str
    ip: str
    mac: str
    port: int
    role: str


@dataclass(frozen=True)
class LabConfig:
    subnet: str
    vip_ip: str
    vip_mac: str
    hosts: tuple[HostSpec, ...]
    switch_name: str
    grpc_address: str
    thrift_port: int
    device_id: int

    @property
    def by_name(self) -> dict[str, HostSpec]:
        return {host.name: host for host in self.hosts}


def _load_yaml(name: str) -> dict[str, Any]:
    with (CONFIG_DIR / name).open(encoding="utf-8") as source:
        content = yaml.safe_load(source)
    if not isinstance(content, dict):
        raise ValueError(f"config/{name} must be a mapping")
    return content


def load_lab_config() -> LabConfig:
    addresses = _load_yaml("addresses.yaml")["network"]
    ports_document = _load_yaml("ports.yaml")
    topology = _load_yaml("topology.yaml")["topology"]
    if topology.get("vlan") is not False:
        raise ValueError("G1a only supports an untagged, no-VLAN topology")
    if topology.get("host_to_host_links_forbidden") is not True:
        raise ValueError("host-to-host links must be forbidden")
    port_by_host = {item["host"]: item for item in ports_document["ports"]}
    if {name: item["number"] for name, item in port_by_host.items()} != EXPECTED_PORTS:
        raise ValueError("ports.yaml does not match the fixed BMv2 1..7 mapping")
    address_entries = [*addresses["clients"], addresses["probe"], *addresses["backends"]]
    hosts = tuple(
        HostSpec(
            name=entry["name"],
            ip=entry["ip"],
            mac=entry["mac"].lower(),
            port=port_by_host[entry["name"]]["number"],
            role=port_by_host[entry["name"]]["role"],
        )
        for entry in address_entries
    )
    switch_name = ports_document["switch"]["name"]
    if switch_name in {host.name for host in hosts}:
        raise ValueError("switch name must not collide with a host name")
    return LabConfig(
        subnet=addresses["subnet"],
        vip_ip=addresses["vip"]["ip"],
        vip_mac=addresses["vip"]["mac"].lower(),
        hosts=hosts,
        switch_name=switch_name,
        grpc_address=ports_document["switch"]["grpc_address"],
        thrift_port=ports_document["switch"]["thrift_port"],
        device_id=ports_document["switch"]["device_id"],
    )
