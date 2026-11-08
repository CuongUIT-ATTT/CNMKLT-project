"""Append-only reconciliation journal with atomic individual records."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import uuid

from controller.models import DesiredState, PipelineIdentity, WriteOutcome


def state_hash(state: DesiredState) -> str:
    """Hash state independent of response order while retaining duplicates."""
    serialized = sorted(entry.canonical_key() for entry in state.entries)
    return hashlib.sha256(json.dumps(serialized, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


class Journal:
    def __init__(self, path: Path) -> None:
        self.path = path

    def append(self, stage: str, identity: PipelineIdentity, desired: DesiredState, *, outcome: WriteOutcome | None = None, actual: DesiredState | None = None, reason: str | None = None, attempt_id: str | None = None) -> str:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "attempt_id": attempt_id or uuid.uuid4().hex,
            "at": datetime.now(timezone.utc).isoformat(),
            "stage": stage,
            "pipeline": asdict(identity),
            "desired_sha256": state_hash(desired),
            "actual_sha256": state_hash(actual) if actual else None,
            "outcome": outcome.value if outcome else None,
            "reason": reason,
        }
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
            handle.flush()
        return str(record["attempt_id"])

    def records(self) -> list[dict[str, object]]:
        if not self.path.exists():
            return []
        result: list[dict[str, object]] = []
        for line_number, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), start=1):
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"corrupt journal at line {line_number}") from error
            if not isinstance(record, dict):
                raise ValueError(f"invalid journal record at line {line_number}")
            result.append(record)
        return result
