from __future__ import annotations

import importlib.util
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


RUNTIME = load_module("g1b_runtime_acceptance", TOOLS / "run_g1b_runtime_acceptance.py")


class G1bRuntimeAcceptanceTests(unittest.TestCase):
    def test_runner_is_separate_from_g1a_and_forbids_legacy_control_paths(self) -> None:
        g1a = (TOOLS / "run_g1a_runtime_acceptance.py").read_text(encoding="utf-8")
        g1b = (TOOLS / "run_g1b_runtime_acceptance.py").read_text(encoding="utf-8")
        self.assertNotIn("WriteRequest", g1a)
        self.assertNotIn("P4RuntimeStub", g1a)
        self.assertIn("BMv2P4RuntimeTransport", g1b)
        self.assertIn("Reconciler", g1b)
        self.assertIn("SetForwardingPipelineConfig", (ROOT / "controller" / "p4runtime_transport.py").read_text(encoding="utf-8"))
        for token in ("mn -c", "pkill", "killall"):
            self.assertNotIn(token, g1b)

    def test_preflight_requires_root_before_reading_artifacts(self) -> None:
        args = type("Args", (), {})()
        with patch.object(RUNTIME, "effective_capabilities", return_value={"euid": 1000, "cap_net_admin": False}), patch.object(RUNTIME, "load_controller_config") as config:
            with self.assertRaisesRegex(RuntimeError, "root and CAP_NET_ADMIN"):
                RUNTIME.make_preflight(args)
        config.assert_not_called()

    def test_runtime_requires_operator_acknowledgement_before_receipt_consumption(self) -> None:
        args = type("Args", (), {"operator_approved_runtime": False, "capture_seconds": 2.0})()
        with patch.object(RUNTIME, "consume_preflight") as consume:
            with self.assertRaisesRegex(RuntimeError, "operator-approved-runtime"):
                RUNTIME.run(args)
        consume.assert_not_called()

    def test_nat_proof_requires_all_translation_tuples_and_macs(self) -> None:
        lab = type("Lab", (), {"vip_ip": "10.0.0.100", "vip_mac": "02:00:00:00:00:64"})()
        backend = type("Backend", (), {"name": "s1", "dip": "10.0.0.11", "mac": "02:00:00:00:00:11"})()
        config = type("Config", (), {"lab": lab, "backends": (backend,)})()
        decoded = (
            "02:00:00:00:00:01 > 02:00:00:00:00:64, IP 10.0.0.1.44444 > 10.0.0.100.80:\n"
            "02:00:00:00:00:01 > 02:00:00:00:00:11, IP 10.0.0.1.44444 > 10.0.0.11.8080:\n"
            "02:00:00:00:00:11 > 02:00:00:00:00:01, IP 10.0.0.11.8080 > 10.0.0.1.44444:\n"
            "02:00:00:00:00:64 > 02:00:00:00:00:01, IP 10.0.0.100.80 > 10.0.0.1.44444:\n"
        )
        proof = RUNTIME._require_nat([{"decoded": decoded}], config, "s1")
        self.assertEqual(proof["backend"], "s1")
        self.assertEqual(proof["required_macs"], [backend.mac, lab.vip_mac])
        with self.assertRaisesRegex(RUNTIME.AcceptanceFailure, "backend destination MAC"):
            RUNTIME._require_nat([{"decoded": decoded.replace(backend.mac, "02:00:00:00:00:aa")}], config, "s1")

    def test_consumption_is_single_use(self) -> None:
        receipt = {"run_id": "a" * 32}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifacts = root / "artifacts"
            artifacts.mkdir()
            receipt_path = artifacts / "receipt.json"
            receipt_path.write_text("{}", encoding="utf-8")
            (root / "controller").mkdir()
            for name in ("p4info", "pipeline", "manifest", "controller-config"):
                (root / name).write_text("{}", encoding="utf-8")
            args = type("Args", (), {"p4info": root / "p4info", "pipeline_json": root / "pipeline", "manifest": root / "manifest", "controller_config": root / "controller-config"})()

            def artifact_path(path: Path | str) -> Path:
                candidate = Path(path)
                if candidate.name == RUNTIME.RECEIPT_CONSUMPTION_DIR:
                    return artifacts / candidate.name
                return candidate

            lab = type("Lab", (), {"device_id": None, "grpc_address": None, "thrift_port": None})()
            with patch.object(RUNTIME, "ROOT", root), patch.object(RUNTIME, "_receipt_path", return_value=receipt_path), patch.object(RUNTIME, "project_path", side_effect=lambda value, **_kwargs: Path(value)), patch.object(RUNTIME, "load_controller_config", return_value=type("Config", (), {"lab": lab})()), patch.object(RUNTIME, "load_pipeline_identity", return_value=type("Identity", (), {"__dict__": {}})()), patch.object(RUNTIME, "_artifact_hashes", return_value={}), patch.object(RUNTIME, "_sha256_tree", return_value={}), patch.object(RUNTIME, "expected_interface_pairs", return_value=[]), patch.object(RUNTIME, "audit", return_value={"status": "PASS", "ovs_baseline": {"status": "PASS"}}), patch.object(RUNTIME, "compare_ovs_baseline", return_value={"status": "PASS"}), patch.object(RUNTIME, "safe_artifact_path", side_effect=artifact_path), patch.object(RUNTIME, "sha256_file", return_value="b" * 64):
                receipt_path.write_text(__import__("json").dumps({
                    "schema": "g1b-preflight-v1", "status": "PASS", "run_id": receipt["run_id"], "generated_at": RUNTIME.utc_now(),
                    "pipeline": {}, "artifact_sha256": {}, "controller_source_sha256": {}, "device_id": None,
                    "grpc_address": None, "thrift_port": None, "expected_interfaces": [], "safety_audit": {"ovs_baseline": {"status": "PASS"}},
                }), encoding="utf-8")
                first = RUNTIME.consume_preflight(receipt_path, args)
                with self.assertRaisesRegex(RuntimeError, "already consumed"):
                    RUNTIME.consume_preflight(receipt_path, args)
        self.assertIn(RUNTIME.RECEIPT_CONSUMPTION_DIR, first["consumption_receipt"])


if __name__ == "__main__":
    unittest.main()
