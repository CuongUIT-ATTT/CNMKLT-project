from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


RUNTIME = load_module("g1a_runtime_acceptance", TOOLS / "run_g1a_runtime_acceptance.py")
ENVIRONMENT = load_module("g1a_environment", TOOLS / "check_environment.py")
SAFETY = load_module("g1a_safety_test", TOOLS / "g1a_safety.py")


class RuntimeAcceptanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = type("Config", (), {"switch_name": "lb", "grpc_address": "127.0.0.1:50051", "thrift_port": 9090, "hosts": ()})()

    def test_fresh_switch_state_requires_no_existing_process_or_listener(self) -> None:
        with tempfile.NamedTemporaryFile() as pipeline:
            with patch.object(RUNTIME, "existing_switches", return_value=[]), patch.object(RUNTIME, "occupied_listeners", return_value=[]):
                evidence = RUNTIME.assert_fresh_switch_state(self.config, Path(pipeline.name))
        self.assertEqual(evidence["preexisting_switches"], [])
        self.assertEqual(evidence["occupied_listeners"], [])
        self.assertIn("never imports", evidence["control_plane_writes"])

    def test_fresh_switch_state_rejects_a_preexisting_bmv2_process(self) -> None:
        with tempfile.NamedTemporaryFile() as pipeline:
            with patch.object(RUNTIME, "existing_switches", return_value=[{"pid": "12", "args": "simple_switch_grpc"}]), patch.object(RUNTIME, "occupied_listeners", return_value=[]):
                with self.assertRaises(RUNTIME.AcceptanceFailure):
                    RUNTIME.assert_fresh_switch_state(self.config, Path(pipeline.name))

    def test_fresh_switch_state_rejects_occupied_control_port(self) -> None:
        with tempfile.NamedTemporaryFile() as pipeline:
            with patch.object(RUNTIME, "existing_switches", return_value=[]), patch.object(RUNTIME, "occupied_listeners", return_value=["LISTEN 0 0 127.0.0.1:50051"]):
                with self.assertRaises(RUNTIME.AcceptanceFailure):
                    RUNTIME.assert_fresh_switch_state(self.config, Path(pipeline.name))

    def test_cleanup_report_preserves_runtime_resource_failures(self) -> None:
        with patch.object(RUNTIME.Path, "exists", return_value=True), patch.object(RUNTIME, "existing_switches", return_value=[{"pid": "44", "args": "simple_switch_grpc"}]):
            errors: list[str] = []
            report = RUNTIME.verify_cleanup(["lb-eth1"], 44, [999999999], [], errors)
        self.assertEqual(report["lingering_interfaces"], ["lb-eth1"])
        self.assertTrue(report["lingering_switches"])
        self.assertTrue(errors)

    def test_runtime_runner_requires_preflight_and_operator_acknowledgement(self) -> None:
        source = (TOOLS / "run_g1a_runtime_acceptance.py").read_text(encoding="utf-8")
        self.assertIn("--operator-approved-runtime", source)
        self.assertIn("consume_fresh_preflight", source)
        self.assertIn("fresh collision revalidation", source)
        self.assertIn("compare_ovs_baseline", source)
        self.assertIn("validate_switch_command", source)

    def test_runtime_runner_source_never_provisions_p4runtime_or_global_cleanup(self) -> None:
        source = (TOOLS / "run_g1a_runtime_acceptance.py").read_text(encoding="utf-8")
        self.assertNotIn("WriteRequest", source)
        self.assertNotIn("from p4runtime", source)
        self.assertNotIn("import p4runtime", source)
        self.assertNotIn("P4RuntimeStub", source)
        self.assertNotIn("mn -c", source)
        self.assertNotIn("ovs-vsctl", source)
        self.assertIn("lb-eth5", source)
        self.assertIn("lb-eth6", source)
        self.assertIn("lb-eth7", source)

    def test_assert_host_runtime_strips_ansi_escape_sequences(self) -> None:
        """Regression: Mininet host shells emit ANSI color codes in ip output."""
        config = self.config
        config.vip_ip = "10.0.0.100"
        config.vip_mac = "00:00:00:00:00:ff"
        spec = type("Spec", (), {"name": "c1", "port": 1, "ip": "10.0.0.1", "mac": "00:00:00:00:00:01"})()
        config.hosts = (spec,)

        # Simulated ANSI-colored ip -o link show output from Mininet host shell
        ansi_link_output = (
            "1: \x1b[1;36mlo\x1b[0m: <LOOPBACK,UP,LOWER_UP> mtu 65536\n"
            "2: \x1b[1;36mc1-eth0\x1b[0m@if123: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500\n"
        )

        calls = {
            "ip -o link show": ansi_link_output,
            "ip -o addr show dev c1-eth0": f"2: c1-eth0 inet \x1b[1;35m{spec.ip}\x1b[0m/24\n",
            "ip route show": "10.0.1.0/24 dev c1-eth0\n",
            "bridge link show 2>&1 || true": "",
            "ip neigh show": (
                f"\x1b[1;35m{config.vip_ip} \x1b[0mdev \x1b[1;36mc1-eth0 \x1b[0m"
                f"lladdr \x1b[1;33m{config.vip_mac} \x1b[0mPERMANENT\n"
            ),
            "ethtool -k c1-eth0": (
                "tx-checksumming: off\nrx-checksumming: off\n"
                "generic-segmentation-offload: off\ngeneric-receive-offload: off\n"
            ),
        }
        host = type("Host", (), {"cmd": lambda self, c: calls.get(c, "")})()

        # Must not raise — the ANSI codes should be stripped before comparison
        RUNTIME.assert_host_runtime(host, spec, config)

    def test_assert_host_runtime_rejects_missing_static_neighbour_with_raw_evidence(self) -> None:
        config = self.config
        config.vip_ip = "10.0.0.100"
        config.vip_mac = "00:00:00:00:00:ff"
        spec = type("Spec", (), {"name": "c1", "port": 1, "ip": "10.0.0.1", "mac": "00:00:00:00:00:01"})()
        config.hosts = (spec,)
        neighbour_output = "\x1b[1;35m10.0.0.100 \x1b[0mdev \x1b[1;36mc1-eth0 \x1b[0mlladdr \x1b[1;33m00:00:00:00:00:ee \x1b[0mPERMANENT\n"
        calls = {
            "ip -o link show": "1: lo: <LOOPBACK>\n2: c1-eth0: <BROADCAST>\n",
            "ip -o addr show dev c1-eth0": "2: c1-eth0 inet 10.0.0.1/24\n",
            "ip route show": "10.0.0.0/24 dev c1-eth0\n",
            "bridge link show 2>&1 || true": "",
            "ip neigh show": neighbour_output,
        }
        host = type("Host", (), {"cmd": lambda self, command: calls.get(command, "")})()

        with self.assertRaisesRegex(RUNTIME.AcceptanceFailure, "c1 static neighbour mismatch") as error:
            RUNTIME.assert_host_runtime(host, spec, config)

        self.assertIn(repr(neighbour_output), str(error.exception))

    def test_assert_host_runtime_rejects_missing_configured_address(self) -> None:
        config = self.config
        config.vip_ip = "10.0.0.100"
        config.vip_mac = "00:00:00:00:00:ff"
        spec = type("Spec", (), {"name": "c1", "port": 1, "ip": "10.0.0.1", "mac": "00:00:00:00:00:01"})()
        config.hosts = (spec,)
        address_output = "2: c1-eth0 inet \x1b[1;35m10.0.0.2\x1b[0m/24 scope global c1-eth0\n"
        calls = {
            "ip -o link show": "1: lo: <LOOPBACK>\n2: c1-eth0: <BROADCAST>\n",
            "ip -o addr show dev c1-eth0": address_output,
        }

        class Host:
            def __init__(self) -> None:
                self.commands: list[str] = []

            def cmd(self, command: str) -> str:
                self.commands.append(command)
                return calls.get(command, "")

        host = Host()
        with self.assertRaisesRegex(RUNTIME.AcceptanceFailure, "c1 lacks configured address 10.0.0.1") as error:
            RUNTIME.assert_host_runtime(host, spec, config)

        self.assertIn("c1-eth0", str(error.exception))
        self.assertIn(repr(address_output), str(error.exception))
        self.assertEqual(host.commands, ["ip -o link show", "ip -o addr show dev c1-eth0"])

    def test_write_host_dump_preserves_raw_device_address_output(self) -> None:
        spec = type("Spec", (), {"name": "c1", "port": 1})()
        raw_address = "2: \x1b[1;36mc1-eth0\x1b[0m inet 10.0.0.1/24 scope global c1-eth0\n"
        calls = {"ip -o addr show dev c1-eth0": raw_address}
        host = type("Host", (), {"cmd": lambda self, command: calls.get(command, "")})()

        with tempfile.TemporaryDirectory() as directory:
            path = RUNTIME.write_host_dump(host, spec, Path(directory))
            dump = path.read_text(encoding="utf-8")

        self.assertIn("## address_device", dump)
        self.assertIn("$ ip -o addr show dev c1-eth0", dump)
        self.assertIn(raw_address.rstrip(), dump)

    def test_host_dump_is_recorded_before_validation_failure(self) -> None:
        spec = type("Spec", (), {"name": "c1"})()
        config = type("Config", (), {"hosts": (spec,)})()
        host = object()
        network = type("Network", (), {"get": lambda self, name: host})()
        result: dict[str, object] = {}
        order: list[str] = []

        with tempfile.TemporaryDirectory() as directory:
            artifact_dir = Path(directory)
            dump_path = artifact_dir / "c1-network.txt"
            with patch.object(RUNTIME, "configure_host", side_effect=lambda *_: order.append("configure")), patch.object(
                RUNTIME, "write_host_dump", side_effect=lambda *_: order.append("dump") or dump_path
            ), patch.object(RUNTIME, "assert_host_runtime", side_effect=lambda *_: order.append("validate") or (_ for _ in ()).throw(RUNTIME.AcceptanceFailure("missing address"))):
                with self.assertRaisesRegex(RUNTIME.AcceptanceFailure, "missing address"):
                    RUNTIME.configure_and_validate_hosts(network, config, artifact_dir, result)

        self.assertEqual(order, ["configure", "dump", "validate"])
        self.assertEqual(result["host_dumps"], {"c1": str(dump_path)})


class SafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        hosts = tuple(type("Host", (), {"name": name, "port": port})() for name, port in (("c1", 1), ("s1", 5)))
        self.config = type("Config", (), {"switch_name": "lb", "grpc_address": "127.0.0.1:50051", "thrift_port": 9090, "hosts": hosts})()

    def test_non_root_namespace_probe_is_blocked_not_failed(self) -> None:
        with patch.object(SAFETY, "effective_capabilities", return_value={"euid": 1000, "cap_net_admin": False}):
            result = SAFETY.namespace_probe()
        self.assertEqual(result["status"], "BLOCKED")

    def test_collision_rejects_existing_project_interface_before_creation(self) -> None:
        def run(command: list[str], _timeout: float) -> dict[str, object]:
            outputs = {
                ("ip", "-o", "link", "show"): "5: lb-eth1: <BROADCAST>\n6: s1: <BROADCAST>\n",
                ("ip", "netns", "list"): "",
                ("ps", "-eo", "pid=,lstart=,args="): "",
                ("ss", "-ltnp"): "",
            }
            return {"command": command, "returncode": 0, "stdout": outputs[tuple(command)], "stderr": ""}
        report = SAFETY.collision_report(self.config, run)
        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(report["collisions"]["interfaces"], ["lb-eth1"])

    def test_collision_rejects_existing_bmv2_and_listener(self) -> None:
        def run(command: list[str], _timeout: float) -> dict[str, object]:
            outputs = {
                ("ip", "-o", "link", "show"): "",
                ("ip", "netns", "list"): "",
                ("ps", "-eo", "pid=,lstart=,args="): "12 Fri Nov 7 12:00:00 2026 simple_switch_grpc --grpc-server-addr 127.0.0.1:50051\n",
                ("ss", "-ltnp"): "LISTEN 0 1 127.0.0.1:50051 0.0.0.0:*\n",
            }
            return {"command": command, "returncode": 0, "stdout": outputs[tuple(command)], "stderr": ""}
        report = SAFETY.collision_report(self.config, run)
        self.assertEqual(report["status"], "FAIL")
        self.assertTrue(report["collisions"]["bmv2_processes"])
        self.assertTrue(report["collisions"]["control_listeners"])

    def test_ovs_baseline_requires_authoritative_command_access(self) -> None:
        def run(command: list[str], _timeout: float) -> dict[str, object]:
            return {"command": command, "returncode": 1, "stdout": "", "stderr": "permission denied"}
        baseline = SAFETY.ovs_baseline(run)
        self.assertEqual(baseline["status"], "BLOCKED")

    def test_ovs_baseline_comparison_detects_protected_change(self) -> None:
        before = {"status": "PASS", "bridge_identity_sha256": "a", "link_identity": {"s1": {"present": True}}}
        after = {"status": "PASS", "bridge_identity_sha256": "b", "link_identity": {"s1": {"present": True}}}
        self.assertEqual(SAFETY.compare_ovs_baseline(before, after)["status"], "FAIL")

    def test_load_fresh_preflight_accepts_checker_envelope(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifacts = root / "artifacts"
            build = root / "build"
            artifacts.mkdir()
            build.mkdir()
            pipeline = build / "load_balancer.json"
            pipeline.write_text("{}", encoding="utf-8")
            expected_names = SAFETY.expected_lab_names(self.config)
            envelope = {
                "mode": "privileged-preflight",
                "status": "PASS",
                "safety_audit": {
                    "mode": "privileged-preflight",
                    "status": "PASS",
                    "run_id": "a" * 32,
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "pipeline": {
                        "path": "build/load_balancer.json",
                        "sha256": SAFETY.sha256_file(pipeline),
                    },
                    "collisions": {"expected": expected_names},
                },
            }
            preflight = artifacts / "g1a-preflight.json"
            preflight.write_text(json.dumps(envelope), encoding="utf-8")
            with patch.object(SAFETY, "ROOT", root), patch.object(SAFETY, "ARTIFACT_ROOT", artifacts):
                loaded = SAFETY.load_fresh_preflight(preflight, self.config, pipeline)
        self.assertEqual(loaded["run_id"], "a" * 32)
        self.assertEqual(loaded["artifact_path"], "artifacts/g1a-preflight.json")

    def test_checker_produced_preflight_envelope_is_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifacts = root / "artifacts"
            build = root / "build"
            artifacts.mkdir()
            build.mkdir()
            pipeline = build / "load_balancer.json"
            pipeline.write_text("{}", encoding="utf-8")
            output = artifacts / "g1a-preflight.json"
            expected_names = SAFETY.expected_lab_names(self.config)
            audit = {
                "mode": "privileged-preflight",
                "status": "PASS",
                "run_id": "b" * 32,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "pipeline": {"path": "build/load_balancer.json", "sha256": SAFETY.sha256_file(pipeline)},
                "collisions": {"expected": expected_names},
            }
            def write_envelope(path: Path, value: dict[str, object]) -> tuple[Path, str]:
                path.write_text(json.dumps(value), encoding="utf-8")
                return path, SAFETY.sha256_file(path)

            with patch.object(ENVIRONMENT, "ROOT", root), patch.object(ENVIRONMENT, "project_path", return_value=pipeline), patch.object(ENVIRONMENT, "safe_artifact_path", return_value=output), patch.object(ENVIRONMENT, "sha256_file", side_effect=SAFETY.sha256_file), patch.object(ENVIRONMENT, "write_json", side_effect=write_envelope), patch.object(ENVIRONMENT, "load_lab_config", return_value=self.config), patch.object(ENVIRONMENT, "audit", return_value=audit), patch.object(ENVIRONMENT, "discover", return_value={"available": True}), patch.object(ENVIRONMENT, "runtime_python_evidence", return_value={"status": "PASS"}):
                with patch.object(sys, "argv", ["check_environment.py", "--privileged-preflight", "--pipeline-json", str(pipeline), "--output", str(output)]):
                    self.assertEqual(ENVIRONMENT.main(), 0)
            with patch.object(SAFETY, "ROOT", root), patch.object(SAFETY, "ARTIFACT_ROOT", artifacts):
                loaded = SAFETY.load_fresh_preflight(output, self.config, pipeline)
        self.assertEqual(loaded["run_id"], "b" * 32)

    def test_checker_envelope_rejects_non_passing_nested_audit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifacts = root / "artifacts"
            build = root / "build"
            artifacts.mkdir()
            build.mkdir()
            pipeline = build / "load_balancer.json"
            pipeline.write_text("{}", encoding="utf-8")
            preflight = artifacts / "g1a-preflight.json"
            preflight.write_text(json.dumps({"mode": "privileged-preflight", "status": "PASS", "safety_audit": {"mode": "privileged-preflight", "status": "FAIL"}}), encoding="utf-8")
            with patch.object(SAFETY, "ROOT", root), patch.object(SAFETY, "ARTIFACT_ROOT", artifacts):
                with self.assertRaisesRegex(ValueError, "not a passing"):
                    SAFETY.load_fresh_preflight(preflight, self.config, pipeline)

    def test_checker_envelope_rejects_stale_and_mismatched_nested_audit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifacts = root / "artifacts"
            build = root / "build"
            artifacts.mkdir()
            build.mkdir()
            pipeline = build / "load_balancer.json"
            pipeline.write_text("{}", encoding="utf-8")
            expected_names = SAFETY.expected_lab_names(self.config)
            audit = {
                "mode": "privileged-preflight",
                "status": "PASS",
                "run_id": "c" * 32,
                "generated_at": (datetime.now(timezone.utc) - timedelta(seconds=SAFETY.PRE_FLIGHT_MAX_AGE_SECONDS + 1)).isoformat(),
                "pipeline": {"path": "build/load_balancer.json", "sha256": SAFETY.sha256_file(pipeline)},
                "collisions": {"expected": expected_names},
            }
            preflight = artifacts / "g1a-preflight.json"
            preflight.write_text(json.dumps({"mode": "privileged-preflight", "status": "PASS", "safety_audit": audit}), encoding="utf-8")
            with patch.object(SAFETY, "ROOT", root), patch.object(SAFETY, "ARTIFACT_ROOT", artifacts):
                with self.assertRaisesRegex(ValueError, "stale"):
                    SAFETY.load_fresh_preflight(preflight, self.config, pipeline)
                audit["generated_at"] = datetime.now(timezone.utc).isoformat()
                audit["pipeline"]["sha256"] = "0" * 64
                preflight.write_text(json.dumps({"mode": "privileged-preflight", "status": "PASS", "safety_audit": audit}), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "does not match the requested pipeline"):
                    SAFETY.load_fresh_preflight(preflight, self.config, pipeline)

    def test_consumed_preflight_cannot_be_reused(self) -> None:
        preflight = {
            "run_id": "a" * 32,
            "artifact_path": "artifacts/g1a-preflight.json",
            "artifact_sha256": "b" * 64,
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receipts = root / SAFETY.PRE_FLIGHT_CONSUMPTION_DIR

            def artifact_path(path: Path | str) -> Path:
                candidate = Path(path)
                return receipts if candidate.name == SAFETY.PRE_FLIGHT_CONSUMPTION_DIR else candidate

            with patch.object(SAFETY, "ROOT", root), patch.object(SAFETY, "load_fresh_preflight", return_value=preflight.copy()), patch.object(SAFETY, "safe_artifact_path", side_effect=artifact_path):
                first = SAFETY.consume_fresh_preflight("unused", self.config, Path("unused"))
                with self.assertRaisesRegex(ValueError, "already consumed"):
                    SAFETY.consume_fresh_preflight("unused", self.config, Path("unused"))
        self.assertEqual(first["run_id"], "a" * 32)
        self.assertIn(SAFETY.PRE_FLIGHT_CONSUMPTION_DIR, first["consumption_receipt"])

    def test_source_safety_rejects_global_cleanup_operations(self) -> None:
        proof = SAFETY.source_safety_proof()
        self.assertEqual(proof["status"], "PASS")

    def test_runtime_interpreter_blocker_prevents_preflight_consumption(self) -> None:
        args = type("Args", (), {"capture_seconds": 3.0, "operator_approved_runtime": True})()
        with patch.object(RUNTIME, "effective_capabilities", return_value={"euid": 0, "cap_net_admin": True}), patch.object(RUNTIME.shutil, "which", return_value="/usr/bin/tool"), patch.object(RUNTIME, "runtime_python_evidence", return_value={"status": "BLOCKED", "errors": ["mininet.net unavailable"]}), patch.object(RUNTIME, "consume_fresh_preflight") as consume:
            with self.assertRaisesRegex(RuntimeError, "selected isolated interpreter cannot satisfy"):
                RUNTIME.run(args)
        consume.assert_not_called()

    def test_runtime_python_evidence_requires_isolated_mininet_contract(self) -> None:
        source = (TOOLS / "g1a_safety.py").read_text(encoding="utf-8")
        for module in ("mininet.cli", "mininet.link", "mininet.net", "mininet.node"):
            self.assertIn(module, source)
        self.assertIn("sys.flags.isolated", source)
        self.assertIn("dist-packages", source)
        self.assertIn("include-system-site-packages = true", source)


class EnvironmentDiscoveryTests(unittest.TestCase):
    def test_environment_profiles_keep_g3_tools_optional(self) -> None:
        source = (TOOLS / "check_environment.py").read_text(encoding="utf-8")
        self.assertIn("G3_TOOLS", source)
        self.assertIn("OPTIONAL_MISSING", source)
        self.assertIn("--privileged-preflight", source)
        self.assertNotIn("--check-network-namespace", source)

    def test_environment_check_keeps_lock_file_out_of_runtime_outputs(self) -> None:
        source = (TOOLS / "check_environment.py").read_text(encoding="utf-8")
        self.assertNotIn("environment.lock.yaml", source)
        self.assertIn("safety_audit", source)
        self.assertIn("runtime_python_evidence", source)
        self.assertIn("selected isolated Mininet import contract", source)


if __name__ == "__main__":
    unittest.main()
