#!/usr/bin/env python3
"""Launch the seven-port controlled Mininet topology for G1a/G1b.

The module imports Mininet lazily so offline config/unit checks do not require it.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from topology.config import LabConfig, load_lab_config
from topology.host_setup import cleanup_host, configure_host, no_bypass_checks
from topology.switch_launcher import SwitchProcess, launch_switch, stop_switch

def expected_interface_pairs(config: LabConfig) -> list[tuple[int, str]]:
    return [
        (host.port, f"{config.switch_name}-eth{host.port}")
        for host in sorted(config.hosts, key=lambda item: item.port)
    ]


def switch_dpid(config: LabConfig) -> str:
    """Return Mininet's required 16-digit hexadecimal datapath identifier."""
    return f"{config.device_id:016x}"


def _load_mininet():
    try:
        from mininet.cli import CLI
        from mininet.link import TCLink
        from mininet.net import Mininet
        from mininet.node import Host, Switch
    except ImportError as error:  # pragma: no cover - target lab only
        raise RuntimeError("BLOCKED: Mininet Python modules are not installed") from error

    class BMv2PortOwner(Switch):
        """Own Mininet interfaces without installing an OVS forwarding path."""

        def start(self, _controllers):
            return None

        def stop(self, deleteIntfs=True):
            return None

    return CLI, TCLink, Mininet, Host, BMv2PortOwner


def build_network(config: LabConfig):
    CLI, TCLink, Mininet, Host, BMv2PortOwner = _load_mininet()
    network = Mininet(controller=None, switch=BMv2PortOwner, host=Host, link=TCLink, autoSetMacs=False)
    switch = network.addSwitch(config.switch_name, dpid=switch_dpid(config))
    for spec in sorted(config.hosts, key=lambda item: item.port):
        host = network.addHost(spec.name, ip="0.0.0.0", mac=spec.mac)
        network.addLink(host, switch, port2=spec.port)
    return network, switch, CLI


def run_lab(pipeline_json: Path, log_dir: Path, interactive: bool) -> int:
    config = load_lab_config()
    network, _switch, cli = build_network(config)
    switch_process: SwitchProcess | None = None
    try:
        network.start()
        switch_process = launch_switch(config, pipeline_json, expected_interface_pairs(config), log_dir / "bmv2.log")
        for spec in config.hosts:
            configure_host(network.get(spec.name), config, spec)
        for spec in config.hosts:
            output = no_bypass_checks(network.get(spec.name), spec)
            (log_dir / f"{spec.name}-network.txt").write_text("\n".join(output), encoding="utf-8")
        if interactive:
            cli(network)
        return 0
    finally:
        cleanup_errors: list[str] = []
        for spec in config.hosts:
            try:
                cleanup_host(network.get(spec.name), spec)
            except Exception as error:
                cleanup_errors.append(f"host cleanup {spec.name}: {error}")
        try:
            stop_switch(switch_process)
        except Exception as error:
            cleanup_errors.append(f"switch cleanup: {error}")
        try:
            network.stop()
        except Exception as error:
            cleanup_errors.append(f"Mininet cleanup: {error}")
        if cleanup_errors:
            raise RuntimeError("; ".join(cleanup_errors))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pipeline-json", type=Path, default=ROOT / "build" / "load_balancer.json")
    parser.add_argument("--log-dir", type=Path, default=ROOT / "artifacts" / "g1a")
    parser.add_argument("--interactive", action="store_true")
    args = parser.parse_args()
    if not args.pipeline_json.exists():
        print(f"BLOCKED: P4 pipeline JSON missing: {args.pipeline_json}", file=sys.stderr)
        return 2
    args.log_dir.mkdir(parents=True, exist_ok=True)
    try:
        return run_lab(args.pipeline_json, args.log_dir, args.interactive)
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
