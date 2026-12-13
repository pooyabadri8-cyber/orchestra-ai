"""Test doubles for the signal-submission boundary (no real signal is ever sent).

``outcome(text, budget)`` turns a historical outcome string into the classified SignalOutcome the
runtime expects, passing through the SAME shared budget's authorisation gate as the real
_signal_verified: "killed" is only reported as a submission if ``budget.authorize()`` permits it."""
from __future__ import annotations

from empire_harness import resources


def outcome(text: str, budget) -> resources.SignalOutcome:
    if text == "killed":
        t = budget.authorize()
        if t is None:
            return resources.SignalOutcome("deadline_denied", "deadline_denied", None, budget.t_floor())
        return resources.SignalOutcome("killed", "submitted", t, budget.t_floor())
    if text == "deadline_denied":
        return resources.SignalOutcome("deadline_denied", "deadline_denied", None, budget.t_floor())
    return resources.SignalOutcome(text, "identity_denied", None, budget.t_floor())
