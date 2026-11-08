from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from controller.config import load_controller_config
from controller.desired_state import build_desired_state, reassign_failed_buckets, reintegrate_recovered_backend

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


RUNTIME = load_module("g2_runtime_acceptance", TOOLS / "run_g2_runtime_acceptance.py")


class G2RuntimeAcceptanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_controller_config()

    def test_runner_stays_separate_and_forbids_global_cleanup(self) -> None:
        text = (TOOLS / "run_g2_runtime_acceptance.py").read_text(encoding="utf-8")
        self.assertIn("g2-preflight-v1", text)
        self.assertIn("HealthStateMachine", text)
        self.assertIn("reintegrate_recovered_backend", text)
        for token in ("mn -c", "pkill", "killall"):
            self.assertNotIn(token, text)

    def test_runtime_requires_operator_acknowledgement_before_receipt(self) -> None:
        args = type("Args", (), {"operator_approved_runtime": False})()
        with patch.object(RUNTIME, "consume_preflight") as consume:
            with self.assertRaisesRegex(RuntimeError, "operator-approved-runtime"):
                RUNTIME.run(args)
        consume.assert_not_called()

    def test_snapshot_requires_complete_192_bucket_coverage(self) -> None:
        snapshot = RUNTIME._snapshot(build_desired_state(self.config), self.config)
        self.assertEqual(snapshot["allocation_by_dip"], {"10.0.0.11": 64, "10.0.0.12": 64, "10.0.0.13": 64})
        partial = type(build_desired_state(self.config))(build_desired_state(self.config).entries[:-1])
        with self.assertRaisesRegex(RUNTIME.AcceptanceFailure, "192"):
            RUNTIME._snapshot(partial, self.config)

    def test_failover_diff_changes_only_s2_historical_buckets(self) -> None:
        baseline = build_desired_state(self.config)
        failed = reassign_failed_buckets(self.config, baseline, {"s1", "s3"})
        diff = RUNTIME._bucket_diff(baseline, failed)
        self.assertEqual(len(diff["changed"]), 64)
        self.assertEqual(len(diff["unchanged"]), 128)

    def test_health_only_recovery_keeps_mapping_until_explicit_reintegration(self) -> None:
        baseline = build_desired_state(self.config)
        failed = reassign_failed_buckets(self.config, baseline, {"s1", "s3"})
        self.assertEqual(RUNTIME._bucket_diff(failed, failed)["changed"], [])
        restored = reintegrate_recovered_backend(self.config, baseline, failed, "s2")
        self.assertEqual(len(RUNTIME._bucket_diff(failed, restored)["changed"]), 64)

    def test_all_down_capability_requires_explicit_drop_entries(self) -> None:
        self.assertTrue(RUNTIME._all_down_capable(self.config, build_desired_state(self.config)))

    def test_capture_drain_is_bounded(self) -> None:
        self.assertEqual(RUNTIME.CAPTURE_DRAIN_SECONDS, 1.0)
        with patch.object(RUNTIME.time, "sleep") as sleep:
            RUNTIME._drain_captures()
        sleep.assert_called_once_with(1.0)

    def test_flow_assertion_records_sampled_distribution_not_equal_share_requirement(self) -> None:
        sample = {
            "events": [
                {"success": True, "backend": "s1"},
                {"success": True, "backend": "s2"},
                {"success": True, "backend": "s2"},
                {"success": True, "backend": "s3"},
            ],
            "distribution": {"s1": 1, "s2": 2, "s3": 1},
        }
        RUNTIME._assert_flow_sample(sample, {"s1", "s2", "s3"}, {"s1", "s2", "s3"})


if __name__ == "__main__":
    unittest.main()
