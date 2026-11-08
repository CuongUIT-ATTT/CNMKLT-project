"""Deterministic in-memory P4Runtime substitutes for controller tests."""
from __future__ import annotations

from controller.models import DesiredState, PipelineIdentity, TableUpdate, UpdateType, WriteOutcome


class FakeTransport:
    def __init__(
        self,
        actual: DesiredState = DesiredState(()),
        *,
        outcome: WriteOutcome = WriteOutcome.APPLIED,
        fail_gate: str | None = None,
        apply_on_write: bool = True,
    ) -> None:
        self.actual = actual
        self.outcome = outcome
        self.fail_gate = fail_gate
        self.apply_on_write = apply_on_write
        self.pipeline_install_required = True
        self.calls: list[str] = []
        self.updates: list[TableUpdate] = []

    def establish_mastership(self, device_id: int, election_id: int) -> None:
        self.calls.append("arbitrate")
        if self.fail_gate == "arbitrate":
            raise RuntimeError("not primary")

    def check_pipeline_before_install(self, identity: PipelineIdentity) -> bool:
        self.calls.append("precheck")
        if self.fail_gate == "precheck":
            raise RuntimeError("pipeline identity cannot be checked")
        return self.pipeline_install_required

    def verify_pipeline(self, identity: PipelineIdentity) -> None:
        self.calls.append("verify")
        if self.fail_gate == "verify":
            raise RuntimeError("pipeline mismatch")

    def install_pipeline(self, identity: PipelineIdentity) -> None:
        self.calls.append("install")
        if self.fail_gate == "install":
            raise RuntimeError("install rejected")

    def write(self, updates: tuple[TableUpdate, ...]) -> WriteOutcome:
        self.calls.append("write")
        self.updates.extend(updates)
        if self.outcome is WriteOutcome.APPLIED and self.apply_on_write:
            current = {entry.match_key(): entry for entry in self.actual.entries}
            for update in updates:
                if update.type is UpdateType.DELETE:
                    current.pop(update.entry.match_key(), None)
                else:
                    current[update.entry.match_key()] = update.entry
            self.actual = DesiredState(tuple(current.values()))
        return self.outcome

    def read_managed_state(self) -> DesiredState:
        self.calls.append("read")
        return self.actual
