from __future__ import annotations

import unittest
from unittest.mock import patch

from topology.config import EXPECTED_PORTS, load_lab_config
from topology.mininet_topology import build_network, expected_interface_pairs, switch_dpid


class TopologyConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_lab_config()

    def test_fixed_bmv2_port_mapping(self) -> None:
        self.assertEqual(self.config.switch_name, "lb")
        self.assertNotIn(self.config.switch_name, {host.name for host in self.config.hosts})
        self.assertEqual({host.name: host.port for host in self.config.hosts}, EXPECTED_PORTS)
        self.assertEqual(
            expected_interface_pairs(self.config),
            [(1, "lb-eth1"), (2, "lb-eth2"), (3, "lb-eth3"), (4, "lb-eth4"),
             (5, "lb-eth5"), (6, "lb-eth6"), (7, "lb-eth7")],
        )
        self.assertEqual(switch_dpid(self.config), "0000000000000001")

    def test_noncanonical_switch_receives_explicit_dpid(self) -> None:
        class FakeMininet:
            def __init__(self, **_kwargs) -> None:
                self.switches: list[tuple[str, dict[str, str]]] = []

            def addSwitch(self, name: str, **kwargs):
                self.switches.append((name, kwargs))
                return object()

            def addHost(self, _name: str, **_kwargs):
                return object()

            def addLink(self, _host, _switch, **_kwargs) -> None:
                return None

        fake_network = FakeMininet()
        with patch("topology.mininet_topology._load_mininet", return_value=(object, object, lambda **_kwargs: fake_network, object, object)):
            network, _switch, _cli = build_network(self.config)

        self.assertIs(network, fake_network)
        self.assertEqual(fake_network.switches, [("lb", {"dpid": "0000000000000001"})])

    def test_addresses_and_macs_are_unique(self) -> None:
        addresses = [host.ip for host in self.config.hosts] + [self.config.vip_ip]
        macs = [host.mac for host in self.config.hosts] + [self.config.vip_mac]
        self.assertEqual(len(addresses), len(set(addresses)))
        self.assertEqual(len(macs), len(set(macs)))
        self.assertEqual(self.config.vip_mac, "02:00:00:00:00:64")

    def test_no_vlan_or_bypass_invariants_are_enforced(self) -> None:
        self.assertEqual(len(self.config.hosts), 7)
        self.assertEqual({host.role for host in self.config.hosts}, {"client", "probe", "backend"})
        self.assertNotIn(0, [host.port for host in self.config.hosts])

    def test_switch_name_collision_is_rejected_before_lab_side_effects(self) -> None:
        addresses = {
            "network": {
                "subnet": "10.0.0.0/24",
                "vip": {"ip": "10.0.0.100", "mac": "02:00:00:00:00:64"},
                "clients": [{"name": "c1", "ip": "10.0.0.1", "mac": "02:00:00:00:00:01"}],
                "probe": {"name": "probe", "ip": "10.0.0.50", "mac": "02:00:00:00:00:50"},
                "backends": [
                    {"name": "c2", "ip": "10.0.0.2", "mac": "02:00:00:00:00:02"},
                    {"name": "c3", "ip": "10.0.0.3", "mac": "02:00:00:00:00:03"},
                    {"name": "s1", "ip": "10.0.0.11", "mac": "02:00:00:00:00:11"},
                    {"name": "s2", "ip": "10.0.0.12", "mac": "02:00:00:00:00:12"},
                    {"name": "s3", "ip": "10.0.0.13", "mac": "02:00:00:00:00:13"},
                ],
            }
        }
        ports = {
            "switch": {"name": "c1", "device_id": 1, "grpc_address": "127.0.0.1:50051", "thrift_port": 9090},
            "ports": [
                {"number": 1, "host": "c1", "role": "client"}, {"number": 2, "host": "c2", "role": "client"},
                {"number": 3, "host": "c3", "role": "client"}, {"number": 4, "host": "probe", "role": "probe"},
                {"number": 5, "host": "s1", "role": "backend"}, {"number": 6, "host": "s2", "role": "backend"},
                {"number": 7, "host": "s3", "role": "backend"},
            ],
        }
        topology = {"topology": {"vlan": False, "host_to_host_links_forbidden": True}}
        with patch("topology.config._load_yaml", side_effect=[addresses, ports, topology]):
            with self.assertRaisesRegex(ValueError, "must not collide"):
                load_lab_config()
