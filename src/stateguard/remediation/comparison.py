"""Exact logical-key comparison of historical and freshly verified checks."""

from __future__ import annotations

from stateguard.evidence.contracts import VerificationCheck, VerificationRun
from stateguard.failure_lab.contracts import VerificationResultState

from .contracts import (
    CheckChange,
    CheckChangeKind,
    ComparisonOutcome,
    FindingComparison,
    RunComparison,
)

_FAIL = VerificationResultState.VERIFIED_FAIL
_PASS = VerificationResultState.VERIFIED_PASS


def _change_kind(
    before: VerificationResultState | None, after: VerificationResultState | None
) -> CheckChangeKind:
    if after == _FAIL:
        return CheckChangeKind.STILL_FAILING if before == _FAIL else CheckChangeKind.NEW_FAILURE
    if before == _FAIL:
        # Only a proven pass resolves a failure. Losing the evidence does not.
        return CheckChangeKind.RESOLVED if after == _PASS else CheckChangeKind.NO_LONGER_PROVEN
    return CheckChangeKind.UNCHANGED if before == after else CheckChangeKind.OTHER_CHANGE


def compare_runs(base: VerificationRun, current: VerificationRun) -> RunComparison:
    """Pair checks only by exact key, and report the ones that exist on one side."""

    before = {item.check_key: item for item in base.checks}
    after = {item.check_key: item for item in current.checks}
    changes: list[CheckChange] = []
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key), after.get(key)
        check = new or old
        assert check is not None
        changes.append(
            CheckChange(
                check_key=key,
                scenario_id=check.scenario_id,
                assertion_key=check.assertion_key,
                before=old.result if old is not None else None,
                after=new.result if new is not None else None,
                change=_change_kind(
                    old.result if old is not None else None,
                    new.result if new is not None else None,
                ),
            )
        )
    changes.sort(key=lambda item: (item.scenario_id.value, item.assertion_key, item.check_key))
    return RunComparison(
        base_run_id=base.run_id, current_run_id=current.run_id, changes=tuple(changes)
    )


def compare_exact_check(
    historical_run: VerificationRun,
    historical_check: VerificationCheck,
    current_run: VerificationRun,
) -> FindingComparison:
    """Correlate only exact VerificationCheckKey identity; never infer similarity."""

    matches = tuple(
        item for item in current_run.checks if item.check_key == historical_check.check_key
    )
    if len(matches) != 1:
        return FindingComparison(
            historical_run_id=historical_run.run_id,
            current_run_id=current_run.run_id,
            check_key=historical_check.check_key,
            outcome=ComparisonOutcome.NOT_DIRECTLY_COMPARABLE,
        )
    current = matches[0]
    outcome = {
        VerificationResultState.VERIFIED_PASS: ComparisonOutcome.PROVEN_RESOLVED,
        VerificationResultState.VERIFIED_FAIL: ComparisonOutcome.STILL_VERIFIED_FAIL,
        VerificationResultState.NOT_APPLICABLE: ComparisonOutcome.NOT_APPLICABLE,
        VerificationResultState.UNVERIFIED: ComparisonOutcome.NOT_PROVEN,
        VerificationResultState.NEEDS_INPUT: ComparisonOutcome.NOT_PROVEN,
        VerificationResultState.STATIC_WARNING: ComparisonOutcome.NOT_PROVEN,
    }[current.result]
    return FindingComparison(
        historical_run_id=historical_run.run_id,
        current_run_id=current_run.run_id,
        check_key=historical_check.check_key,
        outcome=outcome,
        current_check_id=current.check_id,
    )
