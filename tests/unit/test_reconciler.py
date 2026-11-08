from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from controller.config import load_controller_config
from controller.desired_state import build_desired_state
from controller.journal import Journal
from controller.models import ActionCall, DesiredState, PipelineIdentity, ReconciliationStatus, TableEntry, TableKey, UpdateType, WriteOutcome
from controller.reconciler import Reconciler
from tests.unit.fakes_controller import FakeTransport


class ReconcilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.desired = build_desired_state(load_controller_config())
        self.identity = PipelineIdentity(1, "p4info", "json")
        self.tempdir = tempfile.TemporaryDirectory()
        self.journal = Journal(Path(self.tempdir.name) / "journal.jsonl")

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_fresh_state_uses_only_insert_updates(self) -> None:
        transport = FakeTransport()
        result = Reconciler(transport, self.journal, self.identity, 1).reconcile(self.desired)
        self.assertEqual(result.status, ReconciliationStatus.CONFIRMED)
        self.assertEqual(transport.calls, ["arbitrate", "precheck", "install", "verify", "read", "write", "read"])
        self.assertEqual(len(transport.updates), len(self.desired.entries))
        self.assertEqual({update.type for update in transport.updates}, {UpdateType.INSERT})
        self.assertEqual([record["stage"] for record in self.journal.records()], ["PREPARED", "APPLIED", "CONFIRMED"])

    def test_changed_action_uses_modify(self) -> None:
        original = self.desired.entries[0]
        changed = TableEntry(
            original.table,
            original.keys,
            ActionCall("MyIngress.drop_default"),
        )
        actual = DesiredState((changed,) + self.desired.entries[1:])
        transport = FakeTransport(actual=actual)
        transport.pipeline_install_required = False
        result = Reconciler(transport, self.journal, self.identity, 1).reconcile(self.desired)
        self.assertEqual(result.status, ReconciliationStatus.CONFIRMED)
        self.assertEqual([(update.type, update.entry) for update in transport.updates], [(UpdateType.MODIFY, original)])
        self.assertNotIn("install", transport.calls)

    def test_stale_controller_owned_entry_uses_delete(self) -> None:
        stale = TableEntry(
            "MyIngress.backend_ips",
            (TableKey("hdr.ipv4.dstAddr", 0x0A0000FE, 32, "EXACT"),),
            ActionCall("MyIngress.mark_backend_ip"),
        )
        transport = FakeTransport(actual=DesiredState(self.desired.entries + (stale,)))
        transport.pipeline_install_required = False
        result = Reconciler(transport, self.journal, self.identity, 1).reconcile(self.desired)
        self.assertEqual(result.status, ReconciliationStatus.CONFIRMED)
        self.assertEqual([(update.type, update.entry) for update in transport.updates], [(UpdateType.DELETE, stale)])

    def test_pipeline_gate_blocks_writes(self) -> None:
        transport = FakeTransport(fail_gate="precheck")
        result = Reconciler(transport, self.journal, self.identity, 1).reconcile(self.desired)
        self.assertEqual(result.status, ReconciliationStatus.DEGRADED)
        self.assertNotIn("write", transport.calls)

    def test_invalid_election_id_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "nonzero"):
            Reconciler(FakeTransport(), self.journal, self.identity, 0)

    def test_ordinary_reconcile_skips_pipeline_install_and_write(self) -> None:
        transport = FakeTransport(actual=self.desired)
        transport.pipeline_install_required = False
        result = Reconciler(transport, self.journal, self.identity, 1).reconcile(self.desired)
        self.assertEqual(result.status, ReconciliationStatus.CONFIRMED)
        self.assertEqual(transport.calls, ["arbitrate", "precheck", "verify", "read"])
        self.assertEqual([record["stage"] for record in self.journal.records()], ["CONFIRMED"])

    def test_partial_write_is_degraded_even_when_acknowledged(self) -> None:
        transport = FakeTransport(apply_on_write=False)
        result = Reconciler(transport, self.journal, self.identity, 1).reconcile(self.desired)
        self.assertEqual(result.status, ReconciliationStatus.DEGRADED)
        self.assertEqual(result.reason, "readback mismatch")
        self.assertNotIn("CONFIRMED", [record["stage"] for record in self.journal.records()])

    def test_write_timeout_is_degraded_even_if_state_looks_unchanged(self) -> None:
        transport = FakeTransport(outcome=WriteOutcome.UNKNOWN)
        result = Reconciler(transport, self.journal, self.identity, 1).reconcile(self.desired)
        self.assertEqual(result.status, ReconciliationStatus.DEGRADED)
        self.assertEqual(result.write_outcome, WriteOutcome.UNKNOWN)
        self.assertNotIn("CONFIRMED", [record["stage"] for record in self.journal.records()])

    def test_duplicate_readback_entry_is_degraded_without_write(self) -> None:
        transport = FakeTransport(actual=DesiredState(self.desired.entries + (self.desired.entries[0],)))
        transport.pipeline_install_required = False
        result = Reconciler(transport, self.journal, self.identity, 1).reconcile(self.desired)
        self.assertEqual(result.status, ReconciliationStatus.DEGRADED)
        self.assertIn("duplicate controller key", result.reason or "")
        self.assertNotIn("write", transport.calls)

    def test_canonical_readback_ignores_match_and_parameter_order(self) -> None:
        baseline = self.desired.entries[6]
        reordered = type(baseline)(
            baseline.table,
            tuple(reversed(baseline.keys)),
            type(baseline.action)(baseline.action.name, tuple(reversed(baseline.action.params))),
        )
        actual = DesiredState((reordered,) + tuple(entry for entry in self.desired.entries if entry is not baseline))
        transport = FakeTransport(actual=actual)
        transport.pipeline_install_required = False
        result = Reconciler(transport, self.journal, self.identity, 1).reconcile(self.desired)
        self.assertEqual(result.status, ReconciliationStatus.CONFIRMED)
        self.assertNotIn("write", transport.calls)


if __name__ == "__main__":
    unittest.main()
