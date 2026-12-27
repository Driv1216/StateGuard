"""Pure rules for payment sequences: which are valid, and how one is judged."""

from __future__ import annotations

import pytest

from stateguard.failure_lab.contracts import (
    CustomerTargetObservationSummary,
    InflightOverlap,
    ScenarioResultReasonCode,
    SequenceRequestRole,
    SequenceStep,
    ValueFaultObservation,
    VerificationResultState,
)
from stateguard.failure_lab.sequence import (
    SequenceJudgement,
    SequenceRequestObservation,
    delivery_count,
    enumerate_sequences,
    is_settled,
    is_valid_sequence,
    judge_sequence,
)

S = SequenceStep
R = SequenceRequestRole
Reason = ScenarioResultReasonCode
PASS = VerificationResultState.VERIFIED_PASS
FAIL = VerificationResultState.VERIFIED_FAIL
UNVERIFIED = VerificationResultState.UNVERIFIED
CRASH = ValueFaultObservation(terminated_sequence=3)
HELD = ValueFaultObservation(hold_started_sequence=3, hold_released_sequence=4)


def _request(
    role: SequenceRequestRole,
    returned: int = 0,
    *,
    entered: int | None = None,
    escaped: int = 0,
    status: int | None = 200,
    received: bool = True,
    completed: bool = True,
    fault: ValueFaultObservation | None = None,
) -> SequenceRequestObservation:
    entries = returned + escaped if entered is None else entered
    return SequenceRequestObservation(
        role,
        CustomerTargetObservationSummary(
            entered_count=entries,
            returned_normally_count=returned,
            exception_escaped_count=escaped,
            entered_sequences=tuple(range(2, 2 + entries)),
            returned_normally_sequences=tuple(range(10, 10 + returned)),
            exception_escaped_sequences=tuple(range(20, 20 + escaped)),
            request_received_sequences=(1,) if received else (),
            response_completed_sequences=(30,) if completed else (),
            request_aborted_sequences=(),
            http_status_code=status,
        ),
        fault,
    )


def _judge(*requests: SequenceRequestObservation, **options: object) -> SequenceJudgement:
    settings: dict[str, object] = {"probe_required": False, "probe_count": None, "overlap": None}
    settings.update(options)
    return judge_sequence(tuple(requests), **settings)  # type: ignore[arg-type]


def _crashed() -> SequenceRequestObservation:
    return _request(R.CRASHED_DELIVERY, entered=1, status=None, completed=False, fault=CRASH)


def test_enumeration_is_shortest_first_repeatable_and_only_settled() -> None:
    everything = tuple(enumerate_sequences(frozenset(SequenceStep), 4))
    assert everything == tuple(enumerate_sequences(frozenset(SequenceStep), 4))
    assert len(set(everything)) == len(everything)
    counts = [delivery_count(item) for item in everything]
    assert counts == sorted(counts)
    # A plain duplicate is a simpler story than a race between two workers.
    assert everything.index((S.CAPTURED, S.DUPLICATE)) < everything.index((S.INFLIGHT_DUPLICATE,))
    assert everything[0] == (S.CAPTURED,)
    assert all(is_valid_sequence(item) and is_settled(item) for item in everything)
    assert (S.CALLBACK, S.CAPTURED) in everything
    assert (S.CRASH_AT_VALUE, S.REDELIVER) in everything
    assert (S.CALLBACK,) not in everything


def test_enumeration_uses_only_allowed_steps() -> None:
    allowed = frozenset({S.CAPTURED, S.DUPLICATE})
    assert tuple(enumerate_sequences(allowed, 3)) == (
        (S.CAPTURED,),
        (S.CAPTURED, S.DUPLICATE),
        (S.CAPTURED, S.DUPLICATE, S.DUPLICATE),
    )


@pytest.mark.parametrize(
    "steps",
    [
        (S.DUPLICATE,),
        (S.CAPTURED, S.CAPTURED),
        (S.CALLBACK, S.CALLBACK),
        (S.AUTHORIZED, S.AUTHORIZED),
        (S.CAPTURED, S.REDELIVER),
        (S.CRASH_AT_VALUE, S.DUPLICATE),
        (S.CRASH_AT_VALUE, S.REDELIVER, S.REDELIVER),
    ],
)
def test_impossible_payment_histories_are_rejected(steps: tuple[SequenceStep, ...]) -> None:
    assert not is_valid_sequence(steps)


def test_one_delivery_passes_and_two_fail() -> None:
    once = _judge(_request(R.CAPTURED_DELIVERY, 1), _request(R.BROWSER_CALLBACK))
    twice = _judge(_request(R.CAPTURED_DELIVERY, 1), _request(R.BROWSER_CALLBACK, 1))
    assert (once.result, once.reason) == (PASS, Reason.SEQUENCE_DELIVERED_VALUE_ONCE)
    assert (twice.result, twice.reason) == (FAIL, Reason.SEQUENCE_DELIVERED_VALUE_MULTIPLE_TIMES)


def test_no_delivery_fails_only_when_delivery_is_known_to_be_possible() -> None:
    silent = (_request(R.CAPTURED_DELIVERY), _request(R.BROWSER_CALLBACK))
    assert _judge(*silent).result == UNVERIFIED
    assert _judge(*silent, delivery_proven=True).reason == Reason.SEQUENCE_NEVER_DELIVERED_VALUE
    lost = _judge(_crashed(), _request(R.REDELIVERY))
    assert (lost.result, lost.reason) == (FAIL, Reason.SEQUENCE_NEVER_DELIVERED_VALUE)


@pytest.mark.parametrize(
    ("requests", "reason"),
    [
        (
            (_request(R.CAPTURED_DELIVERY, 1, received=False),),
            Reason.REQUEST_LIFECYCLE_UNPROVEN,
        ),
        (
            (_request(R.CAPTURED_DELIVERY, 1, completed=False),),
            Reason.REQUEST_LIFECYCLE_UNPROVEN,
        ),
        ((_request(R.CAPTURED_DELIVERY, 1, entered=2),), Reason.TARGET_TERMINAL_UNPROVEN),
        ((_request(R.CAPTURED_DELIVERY, 1, escaped=1),), Reason.TARGET_TERMINAL_UNPROVEN),
        (
            (_request(R.CAPTURED_DELIVERY, 1, status=500),),
            Reason.SEQUENCE_REQUEST_NOT_ACCEPTED,
        ),
        (
            (_request(R.CRASHED_DELIVERY, status=None), _request(R.REDELIVERY, 1)),
            Reason.VALUE_FAULT_NOT_REACHED,
        ),
        (
            (_request(R.HELD_DELIVERY, 1), _request(R.INFLIGHT_DELIVERY)),
            Reason.VALUE_FAULT_NOT_REACHED,
        ),
        (
            (_request(R.HELD_DELIVERY, 1, fault=HELD), _request(R.INFLIGHT_DELIVERY)),
            Reason.INFLIGHT_OVERLAP_UNPROVEN,
        ),
    ],
)
def test_incomplete_evidence_never_passes_or_fails(
    requests: tuple[SequenceRequestObservation, ...], reason: ScenarioResultReasonCode
) -> None:
    judged = _judge(*requests, delivery_proven=True)
    assert (judged.result, judged.tier, judged.reason) == (UNVERIFIED, None, reason)


def test_a_refused_inflight_duplicate_is_still_a_safe_outcome() -> None:
    judged = _judge(
        _request(R.HELD_DELIVERY, 1, fault=HELD),
        _request(R.INFLIGHT_DELIVERY, status=503),
        overlap=InflightOverlap.COMPLETED_DURING_HOLD,
    )
    assert judged.result == PASS


def test_probe_replaces_target_returns_as_the_measure() -> None:
    entered_twice = (_request(R.CAPTURED_DELIVERY, 1), _request(R.DUPLICATE_DELIVERY, 1))
    assert _judge(*entered_twice, probe_required=True, probe_count=1).result == PASS
    assert _judge(*entered_twice, probe_required=True, probe_count=2).result == FAIL
    missing = _judge(*entered_twice, probe_required=True, probe_count=None)
    assert (missing.result, missing.reason) == (UNVERIFIED, Reason.EFFECT_PROBE_UNAVAILABLE)
    # A probe that sees nothing after the target returned is broken, not a lost order.
    blind = _judge(*entered_twice, probe_required=True, probe_count=0, delivery_proven=True)
    assert blind.result == UNVERIFIED
