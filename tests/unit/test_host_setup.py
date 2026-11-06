from __future__ import annotations

import unittest

from topology.config import load_lab_config
from topology.host_setup import build_cleanup_plan, build_host_setup_plan, static_neighbour_command


class HostSetupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_lab_config()
        self.client = self.config.by_name["c1"]

    def test_setup_plan_disables_offload_and_installs_static_vip_arp(self) -> None:
        plan = build_host_setup_plan(self.config, self.client)
        self.assertEqual(plan.host, "c1")
        self.assertIn("ethtool -K c1-eth0 tx off rx off tso off gso off gro off lro off", plan.commands)
        self.assertIn(
            static_neighbour_command("10.0.0.100", "02:00:00:00:00:64", "c1-eth0"),
            plan.commands,
        )
        self.assertIn(
            static_neighbour_command("10.0.0.11", "02:00:00:00:00:11", "c1-eth0"),
            plan.commands,
        )
        self.assertTrue(any(command.startswith("ip route del default") for command in plan.commands))

    def test_each_host_plan_only_uses_its_single_link(self) -> None:
        for host in self.config.hosts:
            plan = build_host_setup_plan(self.config, host)
            expected_interface = f"{host.name}-eth0"
            self.assertTrue(all(expected_interface in command or command.startswith("ip route del default") for command in plan.commands))

    def test_cleanup_plan_is_idempotent(self) -> None:
        plan = build_cleanup_plan(self.client)
        self.assertEqual(len(plan.commands), 3)
        self.assertTrue(all("|| true" in command for command in plan.commands))
