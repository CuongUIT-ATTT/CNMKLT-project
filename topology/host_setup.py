"""Host setup commands for static ARP, checksum capture and no-bypass checks."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from topology.config import HostSpec, LabConfig


class CommandHost(Protocol):
    name: str

    def cmd(self, command: str) -> str: ...


@dataclass(frozen=True)
class HostCommandPlan:
    host: str
    commands: tuple[str, ...]


def interface_name(host: HostSpec) -> str:
    return f"{host.name}-eth0"


def static_neighbour_command(ip: str, mac: str, device: str) -> str:
    return f"ip neigh replace {ip} lladdr {mac} nud permanent dev {device}"


def build_host_setup_plan(config: LabConfig, host: HostSpec) -> HostCommandPlan:
    device = interface_name(host)
    prefix = config.subnet.split("/", 1)[1]
    commands = [
        f"ip addr flush dev {device}",
        f"ip addr add {host.ip}/{prefix} dev {device}",
        f"ip link set dev {device} address {host.mac}",
        f"ip link set dev {device} up",
        f"ethtool -K {device} tx off rx off tso off gso off gro off lro off",
        "ip route del default 2>/dev/null || true",
        static_neighbour_command(config.vip_ip, config.vip_mac, device),
    ]
    for peer in config.hosts:
        if peer.name != host.name:
            commands.append(static_neighbour_command(peer.ip, peer.mac, device))
    return HostCommandPlan(host=host.name, commands=tuple(commands))


def build_cleanup_plan(host: HostSpec) -> HostCommandPlan:
    device = interface_name(host)
    return HostCommandPlan(
        host=host.name,
        commands=(
            f"ip neigh flush dev {device} 2>/dev/null || true",
            f"ip addr flush dev {device} 2>/dev/null || true",
            f"ip link set dev {device} down 2>/dev/null || true",
        ),
    )


def apply_plan(host: CommandHost, plan: HostCommandPlan) -> list[str]:
    return [host.cmd(command) for command in plan.commands]


def configure_host(host: CommandHost, config: LabConfig, spec: HostSpec) -> list[str]:
    return apply_plan(host, build_host_setup_plan(config, spec))


def cleanup_host(host: CommandHost, spec: HostSpec) -> list[str]:
    return apply_plan(host, build_cleanup_plan(spec))


def no_bypass_checks(host: CommandHost, spec: HostSpec) -> list[str]:
    device = interface_name(spec)
    return [
        host.cmd("ip -o link show"),
        host.cmd("ip route show"),
        host.cmd("ip neigh show"),
        host.cmd(f"ip -o addr show dev {device}"),
    ]
