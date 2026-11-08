"""Transport boundaries used by deterministic controller logic."""
from __future__ import annotations

from typing import Protocol

from controller.models import DesiredState, PipelineIdentity, TableUpdate, WriteOutcome


class P4RuntimeTransport(Protocol):
    """A primary-only P4Runtime session; implementations own wire details."""

    def establish_mastership(self, device_id: int, election_id: int) -> None: ...

    def check_pipeline_before_install(self, identity: PipelineIdentity) -> bool: ...

    def verify_pipeline(self, identity: PipelineIdentity) -> None: ...

    def install_pipeline(self, identity: PipelineIdentity) -> None: ...

    def write(self, updates: tuple[TableUpdate, ...]) -> WriteOutcome: ...

    def read_managed_state(self) -> DesiredState: ...


class HealthProbeTransport(Protocol):
    """Future adapters must execute this from the configured probe namespace."""

    def probe(self, backend_name: str, path: str, timeout_ms: int) -> int | None: ...
