from __future__ import annotations
from pathlib import Path
import unittest
from unittest.mock import patch

from topology.config import load_lab_config
from topology.switch_launcher import build_switch_command, stop_switch, validate_switch_command


class DummyProcess:
    def __init__(self) -> None:
        self.terminated = False

    def poll(self):
        return 0


class SwitchLauncherTests(unittest.TestCase):
    def test_command_uses_configured_ports_and_p4runtime_address(self) -> None:
        config = load_lab_config()
        executable = str(Path.cwd() / "simple_switch_grpc")
        with patch("topology.switch_launcher.require_bmv2", return_value=executable):
            command = build_switch_command(
                config,
                Path("build/load_balancer.json"),
                [(1, "s1-eth1"), (7, "s1-eth7")],
            )
        self.assertEqual(command.count("--"), 1)
        separator = command.index("--")
        self.assertEqual(command[separator - 1], str(Path("build/load_balancer.json").resolve()))
        self.assertEqual(command[separator + 1:separator + 3], ["--grpc-server-addr", "127.0.0.1:50051"])
        self.assertEqual(command[-1], "127.0.0.1:50051")
        self.assertLess(command.index("--thrift-port"), separator)
        self.assertLess(command.index("1@s1-eth1"), separator)
        self.assertLess(command.index("7@s1-eth7"), separator)

    def test_validator_rejects_malformed_pinned_bmv2_argv(self) -> None:
        config = load_lab_config()
        pipeline = Path("build/load_balancer.json")
        interfaces = [(port, f"lb-eth{port}") for port in range(1, 8)]
        executable = str(Path.cwd() / "simple_switch_grpc")
        with patch("topology.switch_launcher.require_bmv2", return_value=executable):
            command = build_switch_command(config, pipeline, interfaces)
        validate_switch_command(command, config, pipeline, interfaces)

        separator = command.index("--")
        malformed: dict[str, list[str]] = {
            "missing separator": command[:separator] + command[separator + 1:],
            "misplaced pipeline": command[:separator - 1] + ["--"] + [command[separator - 1]] + command[separator + 1:],
            "missing device id": command[:command.index("--device-id")] + command[command.index("--device-id") + 2:],
            "missing thrift": command[:command.index("--thrift-port")] + command[command.index("--thrift-port") + 2:],
            "missing interface": command[:command.index("7@lb-eth7") - 1] + command[command.index("7@lb-eth7") + 1:],
            "duplicate interface": command[:command.index("7@lb-eth7") + 1] + ["-i", "7@lb-eth7"] + command[command.index("7@lb-eth7") + 1:],
            "wrong grpc address": command[:-1] + ["127.0.0.1:59999"],
            "duplicate grpc option": command + ["--grpc-server-addr", config.grpc_address],
            "wrong executable": ["simple_switch_grpc"] + command[1:],
        }
        for label, candidate in malformed.items():
            with self.subTest(label=label):
                with self.assertRaisesRegex(ValueError, "invalid BMv2 argv"):
                    validate_switch_command(candidate, config, pipeline, interfaces)

    def test_explicit_executable_is_forwarded_to_bmv2_resolver(self) -> None:
        config = load_lab_config()
        explicit = str(Path.cwd() / "opt" / "bin" / "simple_switch_grpc")
        with patch(
            "topology.switch_launcher.require_bmv2",
            return_value=explicit,
        ) as resolver:
            command = build_switch_command(
                config,
                Path("build/load_balancer.json"),
                [(1, "s1-eth1")],
                executable=explicit,
            )
        resolver.assert_called_once_with(explicit)
        self.assertEqual(command[0], explicit)

    def test_stop_none_is_idempotent(self) -> None:
        stop_switch(None)
