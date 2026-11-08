from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from controller.config import load_controller_config
from controller.desired_state import build_desired_state
from controller.journal import Journal, state_hash
from controller.models import DesiredState, PipelineIdentity


class JournalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.path = Path(self.tempdir.name) / "events.jsonl"
        self.journal = Journal(self.path)
        self.state = build_desired_state(load_controller_config())
        self.identity = PipelineIdentity(1, "a", "b")

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_records_have_deterministic_state_hash(self) -> None:
        self.journal.append("PREPARED", self.identity, self.state)
        record = self.journal.records()[0]
        self.assertEqual(record["desired_sha256"], state_hash(self.state))
        self.assertEqual(record["stage"], "PREPARED")

    def test_equivalent_reordered_state_has_same_hash(self) -> None:
        reordered = DesiredState(tuple(reversed(self.state.entries)))
        self.assertEqual(state_hash(reordered), state_hash(self.state))

    def test_duplicate_missing_and_unexpected_states_have_distinct_hashes(self) -> None:
        duplicate = DesiredState(self.state.entries + (self.state.entries[0],))
        missing = DesiredState(self.state.entries[1:])
        unexpected = DesiredState(self.state.entries + (self.state.entries[0].__class__(
            self.state.entries[0].table,
            (self.state.entries[0].keys[0].__class__("meta.bucket", 192, 32, "EXACT"),),
            self.state.entries[0].action,
        ),))
        baseline = state_hash(self.state)
        self.assertNotEqual(state_hash(duplicate), baseline)
        self.assertNotEqual(state_hash(missing), baseline)
        self.assertNotEqual(state_hash(unexpected), baseline)

    def test_corruption_is_not_silently_ignored(self) -> None:
        self.path.write_text("not-json\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "corrupt journal"):
            self.journal.records()


if __name__ == "__main__":
    unittest.main()
