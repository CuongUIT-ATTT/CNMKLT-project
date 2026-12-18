"""Primary-gated, readback-confirmed desired-state reconciliation."""
from __future__ import annotations

from controller.journal import Journal
from controller.models import (
    DesiredState,
    PipelineIdentity,
    ReconciliationResult,
    ReconciliationStatus,
    TableEntry,
    TableUpdate,
    UpdateType,
    WriteOutcome,
)
from controller.transport import P4RuntimeTransport


class Reconciler:
    def __init__(self, transport: P4RuntimeTransport, journal: Journal, identity: PipelineIdentity, election_id: int) -> None:
        if election_id <= 0:
            raise ValueError("P4Runtime election ID must be nonzero")
        self.transport = transport
        self.journal = journal
        self.identity = identity
        self.election_id = election_id

    @staticmethod
    def _matches(left: DesiredState, right: DesiredState) -> bool:
        """Compare complete state without trusting target-returned ordering.

        A set comparison would hide duplicate or unexpected repeated entries,
        which would let an incomplete readback appear confirmed.
        """
        return sorted(entry.canonical_key() for entry in left.entries) == sorted(
            entry.canonical_key() for entry in right.entries
        )

    @staticmethod
    def _index(entries: DesiredState) -> dict[tuple[object, ...], TableEntry]:
        indexed: dict[tuple[object, ...], TableEntry] = {}
        for entry in entries.entries:
            key = entry.match_key()
            if key in indexed:
                raise ValueError(f"readback contains duplicate controller key: {entry.table}")
            indexed[key] = entry
        return indexed

    @staticmethod
    def _ordered(entries: tuple[TableEntry, ...], *, deleting: bool = False) -> list[TableEntry]:
        """Keep security prerequisites ahead of dependent forwarding state."""
        order = {
            "MyIngress.backend_ips": 0,
            "MyIngress.ipv4_forward_tbl": 1,
            "MyIngress.reverse_nat": 2,
            "MyIngress.flow_pin": 3,
            "MyIngress.bucket_to_server": 4,
        }
        return sorted(
            entries,
            key=lambda entry: ((-order[entry.table] if deleting else order[entry.table]), entry.match_key()),
        )

    @classmethod
    def plan_updates(cls, desired: DesiredState, actual: DesiredState) -> tuple[TableUpdate, ...]:
        """Derive protocol updates from an immediately observed managed state."""
        desired_by_key = cls._index(desired)
        actual_by_key = cls._index(actual)
        updates: list[TableUpdate] = []
        for entry in cls._ordered(desired.entries):
            current = actual_by_key.get(entry.match_key())
            if current is None:
                updates.append(TableUpdate(UpdateType.INSERT, entry))
            elif current.canonical_key() != entry.canonical_key():
                updates.append(TableUpdate(UpdateType.MODIFY, entry))
        for entry in cls._ordered(actual.entries, deleting=True):
            if entry.match_key() not in desired_by_key:
                updates.append(TableUpdate(UpdateType.DELETE, entry))
        return tuple(updates)

    def reconcile(self, desired: DesiredState) -> ReconciliationResult:
        """Reconcile only observed deltas; a write acknowledgement is never proof."""
        try:
            self.transport.establish_mastership(self.identity.device_id, self.election_id)
            install_required = self.transport.check_pipeline_before_install(self.identity)
            if install_required:
                self.transport.install_pipeline(self.identity)
            self.transport.verify_pipeline(self.identity)
            actual = self.transport.read_managed_state()
            updates = self.plan_updates(desired, actual)
        except Exception as error:
            actual = self._read_if_available()
            reason = f"control-plane gate: {error}"
            self.journal.append("DEGRADED", self.identity, desired, actual=actual, reason=reason)
            return ReconciliationResult(ReconciliationStatus.DEGRADED, desired, actual, None, reason)

        if not updates:
            self.journal.append("CONFIRMED", self.identity, desired, actual=actual)
            return ReconciliationResult(ReconciliationStatus.CONFIRMED, desired, actual, None)

        attempt = self.journal.append("PREPARED", self.identity, desired, actual=actual)
        try:
            outcome = self.transport.write(updates)
        except Exception as error:
            actual = self._read_if_available()
            reason = f"write exception: {error}"
            self.journal.append("DEGRADED", self.identity, desired, actual=actual, attempt_id=attempt, reason=reason)
            return ReconciliationResult(ReconciliationStatus.DEGRADED, desired, actual, None, reason)
        if outcome is WriteOutcome.APPLIED:
            self.journal.append("APPLIED", self.identity, desired, outcome=outcome, attempt_id=attempt)
        else:
            self.journal.append("DEGRADED", self.identity, desired, outcome=outcome, attempt_id=attempt, reason="write did not affirm application")
        actual = self._read_if_available()
        if outcome is WriteOutcome.APPLIED and self._matches(desired, actual):
            self.journal.append("CONFIRMED", self.identity, desired, actual=actual, attempt_id=attempt)
            return ReconciliationResult(ReconciliationStatus.CONFIRMED, desired, actual, outcome)
        reason = "readback mismatch" if outcome is WriteOutcome.APPLIED else f"write outcome {outcome.value}"
        self.journal.append("DEGRADED", self.identity, desired, outcome=outcome, actual=actual, attempt_id=attempt, reason=reason)
        return ReconciliationResult(ReconciliationStatus.DEGRADED, desired, actual, outcome, reason)

    def _read_if_available(self) -> DesiredState:
        try:
            return self.transport.read_managed_state()
        except Exception:
            return DesiredState(())
