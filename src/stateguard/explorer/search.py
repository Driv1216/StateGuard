"""The search loop. It knows nothing about processes, so tests can drive it exactly."""

from __future__ import annotations

from collections.abc import Callable

from stateguard.failure_lab.contracts import SequenceStep
from stateguard.failure_lab.sequence import enumerate_sequences

from .contracts import (
    SequenceTrialRecord,
    StopReason,
    TrialState,
    ViolationKind,
    violation_of,
)

BASELINE = (SequenceStep.CAPTURED,)

TrialRunner = Callable[[int, tuple[SequenceStep, ...], bool], SequenceTrialRecord]


def plan_sequences(
    allowed: frozenset[SequenceStep], max_depth: int
) -> tuple[tuple[SequenceStep, ...], ...]:
    planned = tuple(enumerate_sequences(allowed, max_depth))
    if not planned or planned[0] != BASELINE:
        raise ValueError("a search must begin with one plain captured delivery")
    return planned


def search(
    planned: tuple[tuple[SequenceStep, ...], ...],
    run_trial: TrialRunner,
    *,
    keep_going: bool,
    budget_left: Callable[[], bool],
    cancelled: Callable[[], bool],
) -> tuple[tuple[SequenceTrialRecord, ...], StopReason]:
    """Try sequences shortest first until one fails, or none are left.

    The first failure needs no shrinking: every shorter sequence was tried before it.
    With ``keep_going`` the search ends once both kinds of failure have been found.
    """

    trials: list[SequenceTrialRecord] = []
    violations: set[ViolationKind] = set()
    delivery_proven = False
    for ordinal, steps in enumerate(planned, start=1):
        if cancelled():
            return tuple(trials), StopReason.CANCELLED
        if not budget_left():
            return tuple(trials), StopReason.BUDGET_EXHAUSTED
        trial = run_trial(ordinal, steps, delivery_proven)
        trials.append(trial)
        if steps == BASELINE:
            if trial.state not in {TrialState.PASSED, TrialState.FAILED}:
                # If a normal payment proves nothing, no later result would mean anything.
                return tuple(trials), StopReason.BASELINE_UNPROVEN
            delivery_proven = True
        if trial.state == TrialState.FAILED:
            violations.add(violation_of(trial))
            if not keep_going or len(violations) == len(ViolationKind):
                return tuple(trials), StopReason.FIRST_FAILURE
    return tuple(trials), StopReason.ALL_SEQUENCES_TRIED
