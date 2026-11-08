from __future__ import annotations

import unittest
from unittest.mock import patch

from controller.config import load_controller_config


class ControllerConfigTests(unittest.TestCase):
    def test_fixed_controller_policy_and_backend_order(self) -> None:
        config = load_controller_config()
        self.assertEqual(config.bucket_count, 192)
        self.assertEqual(config.backend_order, ("s1", "s2", "s3"))
        self.assertEqual(config.allocation_algorithm, "round_robin")
        self.assertEqual(config.initial_allocation, (("s1", 64), ("s2", 64), ("s3", 64)))
        self.assertEqual(config.policy.probe_host, "probe")
        self.assertEqual(config.policy.health_path, "/health")
        self.assertEqual(config.policy.interval_ms, 500)
        self.assertEqual(config.policy.timeout_ms, 300)
        self.assertEqual(config.policy.down_threshold, 3)
        self.assertEqual(config.policy.up_threshold, 3)
        self.assertEqual(config.policy.transition_cooldown_ms, 2000)

    def _with_buckets(self, mutate) -> None:
        from controller import config as controller_config

        original = controller_config._load_yaml

        def fake(name: str):
            document = original(name)
            if name == "buckets.yaml":
                mutate(document)
            return document

        return patch("controller.config._load_yaml", side_effect=fake)

    def test_rejects_non_deterministic_bucket_policy(self) -> None:
        with self._with_buckets(lambda document: document.__setitem__("assignment_algorithm", "random")):
            with self.assertRaisesRegex(ValueError, "round_robin"):
                load_controller_config()

    def test_rejects_allocation_that_disagrees_with_round_robin(self) -> None:
        with self._with_buckets(lambda document: document.__setitem__("initial_allocation", {"s1": 63, "s2": 65, "s3": 64})):
            with self.assertRaisesRegex(ValueError, "match the supported"):
                load_controller_config()

    def test_rejects_missing_backend_allocation(self) -> None:
        with self._with_buckets(lambda document: document.__setitem__("initial_allocation", {"s1": 96, "s2": 96})):
            with self.assertRaisesRegex(ValueError, "name every configured"):
                load_controller_config()

    def test_rejects_negative_or_non_integer_allocation(self) -> None:
        with self._with_buckets(lambda document: document.__setitem__("initial_allocation", {"s1": -1, "s2": 64, "s3": 129})):
            with self.assertRaisesRegex(ValueError, "non-negative integers"):
                load_controller_config()
        with self._with_buckets(lambda document: document.__setitem__("initial_allocation", {"s1": 64.0, "s2": 64, "s3": 64})):
            with self.assertRaisesRegex(ValueError, "non-negative integers"):
                load_controller_config()


if __name__ == "__main__":
    unittest.main()
