"""Canonical controller value objects independent of P4Runtime protobufs."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Mapping


@dataclass(frozen=True)
class TableKey:
    name: str
    value: int
    bitwidth: int
    match_type: str
    prefix_len: int | None = None

    def __post_init__(self) -> None:
        if self.value < 0 or self.value >= 1 << self.bitwidth:
            raise ValueError(f"{self.name} does not fit {self.bitwidth} bits")
        if self.match_type == "LPM":
            if self.prefix_len is None or not 0 <= self.prefix_len <= self.bitwidth:
                raise ValueError(f"{self.name} requires a valid LPM prefix")
        elif self.prefix_len is not None:
            raise ValueError(f"{self.name} is {self.match_type}, not LPM")


@dataclass(frozen=True)
class ActionCall:
    name: str
    params: tuple[tuple[str, int, int], ...] = ()

    def __post_init__(self) -> None:
        for name, value, bitwidth in self.params:
            if value < 0 or value >= 1 << bitwidth:
                raise ValueError(f"action parameter {name} does not fit {bitwidth} bits")


@dataclass(frozen=True)
class TableEntry:
    table: str
    keys: tuple[TableKey, ...]
    action: ActionCall

    def match_key(self) -> tuple[object, ...]:
        """Identify an entry independently of its programmed action."""
        return (
            self.table,
            tuple(
                sorted(
                    (key.name, key.value, key.bitwidth, key.match_type, key.prefix_len)
                    for key in self.keys
                )
            ),
        )

    def canonical_key(self) -> tuple[object, ...]:
        """Return an order-independent representation of one table entry.

        P4Runtime does not promise the order in which a server returns match
        fields or action parameters, so a readback must not depend on it.
        """
        return self.match_key() + (self.action.name, tuple(sorted(self.action.params)))


@dataclass(frozen=True)
class PipelineIdentity:
    device_id: int
    p4info_sha256: str
    bmv2_json_sha256: str


@dataclass(frozen=True)
class DesiredState:
    entries: tuple[TableEntry, ...]

    def by_table(self) -> Mapping[str, tuple[TableEntry, ...]]:
        tables: dict[str, list[TableEntry]] = {}
        for entry in self.entries:
            tables.setdefault(entry.table, []).append(entry)
        return {name: tuple(entries) for name, entries in tables.items()}


class UpdateType(str, Enum):
    INSERT = "insert"
    MODIFY = "modify"
    DELETE = "delete"


@dataclass(frozen=True)
class TableUpdate:
    type: UpdateType
    entry: TableEntry


class WriteOutcome(str, Enum):
    APPLIED = "applied"
    FAILED = "failed"
    UNKNOWN = "unknown"


class ReconciliationStatus(str, Enum):
    CONFIRMED = "confirmed"
    DEGRADED = "degraded"


@dataclass(frozen=True)
class ReconciliationResult:
    status: ReconciliationStatus
    desired: DesiredState
    actual: DesiredState
    write_outcome: WriteOutcome | None
    reason: str | None = None
