from __future__ import annotations

from collections import Counter
import ipaddress
import unittest

from controller.config import load_controller_config
from controller.desired_state import BACKEND_IPS_TABLE, BUCKET_TABLE, FORWARD_TABLE, REVERSE_NAT_TABLE, bucket_assignments, build_desired_state, reassign_failed_buckets, reintegrate_recovered_backend


class DesiredStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_controller_config()

    def test_initial_state_covers_the_exact_four_table_profile(self) -> None:
        state = build_desired_state(self.config)
        counts = Counter(entry.table for entry in state.entries)
        self.assertEqual(len(state.entries), 205)
        self.assertEqual(counts, {BUCKET_TABLE: 192, REVERSE_NAT_TABLE: 3, BACKEND_IPS_TABLE: 3, FORWARD_TABLE: 7})
        routes = state.by_table()[FORWARD_TABLE]
        self.assertEqual({route.keys[0].prefix_len for route in routes}, {32})
        self.assertNotIn(int(ipaddress.ip_address(self.config.lab.vip_ip)), {route.keys[0].value for route in routes})

    def test_vip_route_regression_uses_canonical_integer(self) -> None:
        vip = int(ipaddress.ip_address(self.config.lab.vip_ip))
        self.assertNotIn(vip, {route.keys[0].value for route in build_desired_state(self.config).by_table()[FORWARD_TABLE]})

    def test_round_robin_is_deterministic_and_equal(self) -> None:
        first = build_desired_state(self.config)
        second = build_desired_state(self.config)
        self.assertEqual(first, second)
        assignments = bucket_assignments(first)
        self.assertEqual(set(assignments), set(range(192)))
        self.assertEqual(Counter(assignments.values()), {"10.0.0.11": 64, "10.0.0.12": 64, "10.0.0.13": 64})

    def test_down_backend_changes_only_its_buckets_and_recovery_does_not_rebalance(self) -> None:
        baseline = bucket_assignments(build_desired_state(self.config))
        failed_state = reassign_failed_buckets(self.config, build_desired_state(self.config), {"s2", "s3"})
        failed = bucket_assignments(failed_state)
        for bucket, dip in baseline.items():
            if dip in {"10.0.0.11"}:
                self.assertNotEqual(failed[bucket], dip)
            else:
                self.assertEqual(failed[bucket], dip)
        recovered = bucket_assignments(reassign_failed_buckets(self.config, failed_state, {"s1", "s2", "s3"}))
        self.assertEqual(recovered, failed)

    def test_all_down_preserves_192_explicit_drop_entries(self) -> None:
        state = reassign_failed_buckets(self.config, build_desired_state(self.config), set())
        buckets = state.by_table()[BUCKET_TABLE]
        self.assertEqual({entry.keys[0].value for entry in buckets}, set(range(192)))
        self.assertEqual({entry.action.name for entry in buckets}, {"MyIngress.drop_default"})

    def test_controlled_reintegration_restores_only_recovered_historical_buckets(self) -> None:
        baseline = build_desired_state(self.config)
        failed = reassign_failed_buckets(self.config, baseline, {"s1", "s3"})
        restored = reintegrate_recovered_backend(self.config, baseline, failed, "s2")
        baseline_assignments = bucket_assignments(baseline)
        failed_assignments = bucket_assignments(failed)
        restored_assignments = bucket_assignments(restored)
        self.assertEqual(restored_assignments, baseline_assignments)
        for bucket, dip in baseline_assignments.items():
            if dip != "10.0.0.12":
                self.assertEqual(failed_assignments[bucket], restored_assignments[bucket])

    def test_controlled_reintegration_rejects_unrelated_bucket_changes(self) -> None:
        baseline = build_desired_state(self.config)
        failed = reassign_failed_buckets(self.config, baseline, {"s1", "s3"})
        tampered = reassign_failed_buckets(self.config, failed, {"s2", "s3"})
        with self.assertRaisesRegex(ValueError, "another backend"):
            reintegrate_recovered_backend(self.config, baseline, tampered, "s2")

    def test_reverse_nat_and_backend_ip_entries_cover_every_backend(self) -> None:
        state = build_desired_state(self.config)
        reverse = state.by_table()[REVERSE_NAT_TABLE]
        backend_ips = state.by_table()[BACKEND_IPS_TABLE]
        self.assertEqual({entry.keys[0].value for entry in reverse}, {5, 6, 7})
        self.assertEqual({entry.keys[2].value for entry in reverse}, {8080})
        self.assertEqual(len(backend_ips), 3)

    def test_direct_backend_protection_uses_only_configured_dips(self) -> None:
        state = build_desired_state(self.config)
        protected = {entry.keys[0].value for entry in state.by_table()[BACKEND_IPS_TABLE]}
        configured = {int(backend.dip.split(".")[-1]) for backend in self.config.backends}
        self.assertEqual({value & 0xFF for value in protected}, configured)
        self.assertNotIn(int(self.config.lab.vip_ip.split(".")[-1]), {value & 0xFF for value in protected})


if __name__ == "__main__":
    unittest.main()
