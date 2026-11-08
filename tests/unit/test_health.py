from __future__ import annotations

import unittest

from controller.config import load_controller_config
from controller.health import HealthStateMachine


class HealthStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.machine = HealthStateMachine(load_controller_config().policy)

    def test_three_non_200_results_mark_backend_down(self) -> None:
        self.assertFalse(self.machine.observe("s1", 503, 0.0))
        self.assertFalse(self.machine.observe("s1", None, 0.5))
        self.assertTrue(self.machine.observe("s1", 500, 2.1))
        self.assertNotIn("s1", self.machine.healthy())

    def test_three_200_results_after_cooldown_mark_backend_up(self) -> None:
        for moment in (0.0, 0.5, 2.1):
            self.machine.observe("s1", 503, moment)
        self.assertFalse(self.machine.observe("s1", 200, 2.2))
        self.assertFalse(self.machine.observe("s1", 200, 2.7))
        self.assertTrue(self.machine.observe("s1", 200, 4.2))
        self.assertIn("s1", self.machine.healthy())

    def test_down_threshold_during_cooldown_is_not_erased_by_later_success(self) -> None:
        for moment in (0.0, 0.1, 0.2):
            self.machine.observe("s1", 503, moment)
        for moment in (2.3, 2.4):
            self.machine.observe("s1", 200, moment)
        self.assertTrue(self.machine.observe("s1", 200, 2.5))
        self.assertFalse(self.machine.observe("s1", 503, 2.6))
        self.assertFalse(self.machine.observe("s1", 503, 2.7))
        self.assertFalse(self.machine.observe("s1", 503, 2.8))
        self.assertFalse(self.machine.observe("s1", 200, 3.0))
        self.assertTrue(self.machine.observe("s1", 200, 4.6))
        self.assertNotIn("s1", self.machine.healthy())

    def test_up_threshold_during_cooldown_is_not_erased_by_later_failure(self) -> None:
        for moment in (0.0, 0.1, 0.2):
            self.machine.observe("s1", 503, moment)
        for moment in (0.3, 0.4, 0.5):
            self.machine.observe("s1", 200, moment)
        self.assertFalse(self.machine.observe("s1", 503, 1.0))
        self.assertTrue(self.machine.observe("s1", 503, 2.2))
        self.assertIn("s1", self.machine.healthy())

    def test_cooldown_prevents_rapid_toggle(self) -> None:
        for moment in (0.0, 0.5, 2.1):
            self.machine.observe("s1", 503, moment)
        self.assertFalse(self.machine.observe("s1", 200, 2.2))
        self.assertFalse(self.machine.observe("s1", 200, 2.3))
        self.assertFalse(self.machine.observe("s1", 200, 2.4))


if __name__ == "__main__":
    unittest.main()
