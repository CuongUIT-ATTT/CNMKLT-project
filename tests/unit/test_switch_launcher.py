from __future__ import annotations
from pathlib import Path
import unittest
from unittest.mock import patch

from topology.config import load_lab_config
from topology.switch_launcher import build_switch_command, stop_switch


class DummyProcess:
    def __init__(self) -> None:
        self.terminated = False

    def poll(self):
        return 0


class SwitchLauncherTests(unittest.TestCase):
    def test_command_uses_configured_ports_and_p4runtime_address(self) -> None:
        config = load_lab_config()
        with patch("topology.switch_launcher.require_bmv2", return_value="/usr/bin/simple_switch_grpc"):
            command = build_switch_command(
                config,
                Path("build/load_balancer.json"),
                [(1, "s1-eth1"), (7, "s1-eth7")],
            )
        self.assertIn("--grpc-server-addr", command)
        self.assertIn("127.0.0.1:50051", command)
        self.assertEqual(command[-1], "build/load_balancer.json")
        self.assertIn("1@s1-eth1", command)
        self.assertIn("7@s1-eth7", command)

    def test_stop_none_is_idempotent(self) -> None:
        stop_switch(None)
