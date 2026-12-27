"""The search loop and its evidence rules, driven without any processes."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import ValidationError

from stateguard.contracts.identity import new_scenario_execution_id, sha256_digest
from stateguard.explorer.contracts import (
    ExplorationOutcome,
    ReplayEvent,
    ReplayRequest,
    ReplayWorker,
    SequenceTrialRecord,
    StopReason,
    TrialState,
    ViolationKind,
    derive_counterexamples,
    derive_outcome,
)
from stateguard.explorer.search import plan_sequences, search
from stateguard.failure_lab.contracts import (
    ScenarioResultReasonCode,
    SequenceOutcomeEvidence,
    SequenceRequestRole,
    SequenceStep,
    ValueMeasure,
    VerificationResultState,
)
from stateguard.runtime.contracts import RuntimeObservationKind

S = SequenceStep
ALL = frozenset(SequenceStep)
NODE = f"sgnode_{'0' * 32}"
_REASONS = {
    0: ScenarioResultReasonCode.SEQUENCE_NEVER_DELIVERED_VALUE,
    1: ScenarioResultReasonCode.SEQUENCE_DELIVERED_VALUE_ONCE,
    2: ScenarioResultReasonCode.SEQUENCE_DELIVERED_VALUE_MULTIPLE_TIMES,
}


def _trial(
    ordinal: int, steps: tuple[SequenceStep, ...], delivered: int | None
) -> SequenceTrialRecord:
    if delivered is None:
        return SequenceTrialRecord(
            ordinal=ordinal,
            execution_id=new_scenario_execution_id(),
            steps=steps,
            state=TrialState.UNVERIFIED,
            result=VerificationResultState.UNVERIFIED,
            reason=ScenarioResultReasonCode.REQUEST_LIFECYCLE_UNPROVEN,
            duration_ms=1,
        )
    passed = delivered == 1
    return SequenceTrialRecord(
        ordinal=ordinal,
        execution_id=new_scenario_execution_id(),
        steps=steps,
        state=TrialState.PASSED if passed else TrialState.FAILED,
        result=(
            VerificationResultState.VERIFIED_PASS
            if passed
            else VerificationResultState.VERIFIED_FAIL
        ),
        reason=_REASONS[delivered],
        outcome=SequenceOutcomeEvidence(
            measure=ValueMeasure.TARGET_RETURNS,
            delivered_count=delivered,
            target_returned_count=delivered,
        ),
        duration_ms=1,
        transcript_fingerprints=(sha256_digest(b"transcript"),),
        requests=(
            ReplayRequest(
                ordinal=0,
                role=SequenceRequestRole.CAPTURED_DELIVERY,
                worker=ReplayWorker.A,
                status_code=200,
                returned_count=delivered,
            ),
        ),
        timeline=(
            ReplayEvent(
                at_us=0,
                request_ordinal=0,
                worker=ReplayWorker.A,
                kind=RuntimeObservationKind.REQUEST_RECEIVED,
                graph_node_id=NODE,
            ),
        ),
    )


def _search(
    deliveries: Callable[[tuple[SequenceStep, ...]], int | None],
    *,
    keep_going: bool = False,
    budget: int = 10_000,
    cancel_after: int = 10_000,
    depth: int = 3,
) -> tuple[tuple[SequenceTrialRecord, ...], StopReason, int]:
    planned = plan_sequences(ALL, depth)
    ran: list[tuple[SequenceStep, ...]] = []

    def run(ordinal: int, steps: tuple[SequenceStep, ...], proven: bool) -> SequenceTrialRecord:
        assert proven == (ordinal > 1)
        ran.append(steps)
        return _trial(ordinal, steps, deliveries(steps))

    trials, reason = search(
        planned,
        run,
        keep_going=keep_going,
        budget_left=lambda: len(ran) < budget,
        cancelled=lambda: len(ran) >= cancel_after,
    )
    return trials, reason, len(planned)


def test_first_failure_is_the_shortest_one() -> None:
    trials, reason, planned = _search(lambda steps: 2 if S.CALLBACK in steps else 1)
    assert reason == StopReason.FIRST_FAILURE
    assert derive_outcome(trials, planned) == ExplorationOutcome.COUNTEREXAMPLE_FOUND
    (found,) = derive_counterexamples(trials)
    assert found.steps == (S.CAPTURED, S.CALLBACK)
    assert found.shortest_proven


def test_keep_going_collects_the_shortest_of_each_kind() -> None:
    def deliveries(steps: tuple[SequenceStep, ...]) -> int:
        if S.CRASH_AT_VALUE in steps:
            return 0
        return 2 if S.CALLBACK in steps else 1

    trials, reason, _ = _search(deliveries, keep_going=True)
    assert reason == StopReason.FIRST_FAILURE
    assert [(item.violation, item.steps) for item in derive_counterexamples(trials)] == [
        (ViolationKind.DUPLICATE_VALUE, (S.CAPTURED, S.CALLBACK)),
        (ViolationKind.LOST_VALUE, (S.CRASH_AT_VALUE, S.REDELIVER)),
    ]


def test_clean_needs_every_sequence_tried_and_proven() -> None:
    trials, reason, planned = _search(lambda steps: 1)
    assert (reason, len(trials)) == (StopReason.ALL_SEQUENCES_TRIED, planned)
    assert derive_outcome(trials, planned) == ExplorationOutcome.NO_FAILURE_FOUND

    trials, reason, planned = _search(lambda steps: None if S.DUPLICATE in steps else 1)
    assert reason == StopReason.ALL_SEQUENCES_TRIED
    assert derive_outcome(trials, planned) == ExplorationOutcome.INCOMPLETE


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({"budget": 4}, StopReason.BUDGET_EXHAUSTED),
        ({"cancel_after": 4}, StopReason.CANCELLED),
    ],
)
def test_stopping_early_is_never_a_pass(options: dict[str, int], expected: StopReason) -> None:
    trials, reason, planned = _search(lambda steps: 1, **options)
    assert (reason, len(trials)) == (expected, 4)
    assert derive_outcome(trials, planned) == ExplorationOutcome.INCOMPLETE


def test_an_unproven_baseline_stops_the_search() -> None:
    trials, reason, planned = _search(lambda steps: None)
    assert (reason, len(trials)) == (StopReason.BASELINE_UNPROVEN, 1)
    assert derive_outcome(trials, planned) == ExplorationOutcome.INCOMPLETE


def test_a_shorter_unproven_sequence_is_admitted_in_the_counterexample() -> None:
    def deliveries(steps: tuple[SequenceStep, ...]) -> int | None:
        if len(steps) == 2:
            return None
        return 2 if len(steps) == 3 else 1

    trials, _, _ = _search(deliveries)
    (found,) = derive_counterexamples(trials)
    assert not found.shortest_proven


def test_a_trial_cannot_claim_a_verdict_its_evidence_does_not_support() -> None:
    proven = _trial(1, (S.CAPTURED,), 1)
    for change in (
        {"timeline": ()},
        {"transcript_fingerprints": ()},
        {"outcome": None},
        {"result": VerificationResultState.VERIFIED_FAIL},
    ):
        with pytest.raises(ValidationError):
            SequenceTrialRecord.model_validate(proven.model_dump() | change)
