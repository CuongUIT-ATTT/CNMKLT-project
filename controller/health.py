"""Pure health hysteresis for G1b backend selection."""
from __future__ import annotations

from dataclasses import dataclass

from controller.config import ControllerPolicy


@dataclass
class BackendHealth:
    up: bool = True
    successes: int = 0
    failures: int = 0
    last_transition_monotonic: float = float("-inf")
    pending_transition: bool | None = None


class HealthStateMachine:
    def __init__(self, policy: ControllerPolicy) -> None:
        self.policy = policy
        self.backends: dict[str, BackendHealth] = {}

    def observe(self, backend: str, status_code: int | None, monotonic_now: float) -> bool:
        """Return True exactly when an eligible UP/DOWN transition occurs."""
        state = self.backends.setdefault(backend, BackendHealth())
        success = status_code == 200
        if success:
            state.successes += 1
            state.failures = 0
        else:
            state.failures += 1
            state.successes = 0
        cooldown = self.policy.transition_cooldown_ms / 1000
        if state.up and state.failures >= self.policy.down_threshold:
            state.pending_transition = False
        elif not state.up and state.successes >= self.policy.up_threshold:
            state.pending_transition = True

        if (
            state.pending_transition is not None
            and monotonic_now - state.last_transition_monotonic >= cooldown
        ):
            state.up = state.pending_transition
            state.pending_transition = None
            state.successes = 0
            state.failures = 0
            state.last_transition_monotonic = monotonic_now
            return True
        return False

    def healthy(self) -> set[str]:
        return {name for name, state in self.backends.items() if state.up}
