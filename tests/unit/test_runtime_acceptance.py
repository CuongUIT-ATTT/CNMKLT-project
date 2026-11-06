from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


RUNTIME = load_module("g1a_runtime_acceptance", ROOT / "tools" / "run_g1a_runtime_acceptance.py")
ENVIRONMENT = load_module("g1a_environment", ROOT / "tools" / "check_environment.py")


class RuntimeAcceptanceTests(unittest.TestCase):
    def test_fresh_switch_state_requires_no_existing_process_or_listener(self) -> None:
        config = type("Config", (), {"grpc_address": "127.0.0.1:50051", "thrift_port": 9090})()
        with tempfile.NamedTemporaryFile() as pipeline:
            with patch.object(RUNTIME, "existing_switches", return_value=[]), patch.object(RUNTIME, "occupied_listeners", return_value=[]):
                evidence = RUNTIME.assert_fresh_switch_state(config, Path(pipeline.name))
        self.assertEqual(evidence["preexisting_switches"], [])
        self.assertEqual(evidence["occupied_listeners"], [])
        self.assertIn("never imports", evidence["control_plane_writes"])

    def test_fresh_switch_state_rejects_a_preexisting_bmv2_process(self) -> None:
        config = type("Config", (), {"grpc_address": "127.0.0.1:50051", "thrift_port": 9090})()
        with tempfile.NamedTemporaryFile() as pipeline:
            with patch.object(RUNTIME, "existing_switches", return_value=[{"pid": "12", "args": "simple_switch_grpc"}]), patch.object(RUNTIME, "occupied_listeners", return_value=[]):
                with self.assertRaises(RUNTIME.AcceptanceFailure):
                    RUNTIME.assert_fresh_switch_state(config, Path(pipeline.name))

    def test_fresh_switch_state_rejects_occupied_control_port(self) -> None:
        config = type("Config", (), {"grpc_address": "127.0.0.1:50051", "thrift_port": 9090})()
        with tempfile.NamedTemporaryFile() as pipeline:
            with patch.object(RUNTIME, "existing_switches", return_value=[]), patch.object(RUNTIME, "occupied_listeners", return_value=["LISTEN 0 0 127.0.0.1:50051"]):
                with self.assertRaises(RUNTIME.AcceptanceFailure):
                    RUNTIME.assert_fresh_switch_state(config, Path(pipeline.name))

    def test_cleanup_report_preserves_runtime_resource_failures(self) -> None:
        with patch.object(RUNTIME.Path, "exists", return_value=True), patch.object(RUNTIME, "existing_switches", return_value=[{"pid": "44", "args": "simple_switch_grpc"}]):
            errors: list[str] = []
            report = RUNTIME.verify_cleanup(["lb-eth1"], 44, [999999999], [], errors)
        self.assertEqual(report["lingering_interfaces"], ["lb-eth1"])
        self.assertTrue(report["lingering_switches"])
        self.assertTrue(errors)

    def test_runtime_runner_source_never_provisions_p4runtime(self) -> None:
        source = (ROOT / "tools" / "run_g1a_runtime_acceptance.py").read_text(encoding="utf-8")
        self.assertNotIn("WriteRequest", source)
        self.assertNotIn("from p4runtime", source)
        self.assertNotIn("import p4runtime", source)
        self.assertNotIn("P4RuntimeStub", source)
        self.assertIn("lb-eth5", source)
        self.assertIn("lb-eth6", source)
        self.assertIn("lb-eth7", source)
        self.assertIn("listening on", source)
        self.assertIn("SIGINT", source)


class EnvironmentDiscoveryTests(unittest.TestCase):
    def test_environment_check_keeps_lock_file_out_of_runtime_outputs(self) -> None:
        source = (ROOT / "tools" / "check_environment.py").read_text(encoding="utf-8")
        self.assertNotIn("environment.lock.yaml", source)
        self.assertIn("network_namespace_probe", source)
        self.assertIn("p4runtime_lib", source)

    def test_non_root_namespace_probe_is_blocked_not_failed(self) -> None:
        with patch.object(ENVIRONMENT.os, "geteuid", return_value=1000):
            result = ENVIRONMENT.run_namespace_probe()
        self.assertEqual(result["classification"], "BLOCKED")
        self.assertFalse(result["available"])


if __name__ == "__main__":
    unittest.main()
