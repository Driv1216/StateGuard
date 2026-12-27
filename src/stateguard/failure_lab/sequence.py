"""Payment event sequences: valid steps, signed inputs, and deterministic judgement.

One sequence describes everything that happens to a single payment. The same
judgement serves the named scenarios SG-09 to SG-11 and the sequence explorer.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from stateguard.contracts.common import ScenarioExecutionId, Sha256Digest
from stateguard.contracts.identity import fingerprint_json, sha256_digest
from stateguard.graph.contracts import CheckoutRequestBinding
from stateguard.rules.razorpay import RazorpayProtocolRuleId, razorpay_rule_fingerprint

from .captured_webhook import prepare_payment_webhook_event
from .contracts import (
    CustomerTargetObservationSummary,
    EvidenceTier,
    InflightOverlap,
    PaymentSequenceInputReference,
    PaymentSequenceRequestReference,
    ScenarioResultReasonCode,
    SequenceOutcomeEvidence,
    SequenceRequestRole,
    SequenceStep,
    ValueFaultObservation,
    ValueMeasure,
    VerificationResultState,
)
from .sg06 import render_checkout_request, sign_checkout_payment

SG09_SEQUENCES: Mapping[str, tuple[SequenceStep, ...]] = {
    "CALLBACK_THEN_WEBHOOK_VALUE_ONCE": (SequenceStep.CALLBACK, SequenceStep.CAPTURED),
    "WEBHOOK_THEN_CALLBACK_VALUE_ONCE": (SequenceStep.CAPTURED, SequenceStep.CALLBACK),
}
SG10_SEQUENCE = (SequenceStep.CRASH_AT_VALUE, SequenceStep.REDELIVER)
SG11_SEQUENCE = (SequenceStep.INFLIGHT_DUPLICATE,)

_CAPTURE_RULES = (
    RazorpayProtocolRuleId.PAYMENT_CAPTURED_WEBHOOK_EVENT,
    RazorpayProtocolRuleId.WEBHOOK_SIGNATURE_RAW_BODY,
)


def _definition(
    scenario: str, invariant: str, rules: tuple[RazorpayProtocolRuleId, ...]
) -> Sha256Digest:
    return fingerprint_json(
        {
            "scenario": scenario,
            "definition_version": 1,
            "invariant": invariant,
            "rules": tuple(razorpay_rule_fingerprint(item) for item in (*_CAPTURE_RULES, *rules)),
        }
    )


SG09_DEFINITION_FINGERPRINT = _definition(
    "SG-09",
    "callback and captured webhook for one payment deliver value once in either order",
    (
        RazorpayProtocolRuleId.CHECKOUT_RETURN_SEPARATE_FROM_WEBHOOK,
        RazorpayProtocolRuleId.CHECKOUT_SERVER_SIGNATURE_VERIFICATION,
        RazorpayProtocolRuleId.CHECKOUT_SERVER_ORDER_ID,
    ),
)
SG10_DEFINITION_FINGERPRINT = _definition(
    "SG-10",
    "redelivery to a fresh process after a crash at the value target delivers value once",
    (RazorpayProtocolRuleId.WEBHOOK_RETRY_ON_UNSUCCESSFUL_ACK,),
)
SG11_DEFINITION_FINGERPRINT = _definition(
    "SG-11",
    "the same event reaching a second worker while the first fulfils it adds no value",
    (
        RazorpayProtocolRuleId.WEBHOOK_DUPLICATE_DELIVERY,
        RazorpayProtocolRuleId.WEBHOOK_RETRY_ON_UNSUCCESSFUL_ACK,
    ),
)

_CAPTURE_STEPS = frozenset(
    {SequenceStep.CAPTURED, SequenceStep.CRASH_AT_VALUE, SequenceStep.INFLIGHT_DUPLICATE}
)
_STEP_ROLES: Mapping[SequenceStep, tuple[SequenceRequestRole, ...]] = {
    SequenceStep.CAPTURED: (SequenceRequestRole.CAPTURED_DELIVERY,),
    SequenceStep.DUPLICATE: (SequenceRequestRole.DUPLICATE_DELIVERY,),
    SequenceStep.AUTHORIZED: (SequenceRequestRole.AUTHORIZED_DELIVERY,),
    SequenceStep.CALLBACK: (SequenceRequestRole.BROWSER_CALLBACK,),
    SequenceStep.CRASH_AT_VALUE: (SequenceRequestRole.CRASHED_DELIVERY,),
    SequenceStep.REDELIVER: (SequenceRequestRole.REDELIVERY,),
    SequenceStep.INFLIGHT_DUPLICATE: (
        SequenceRequestRole.HELD_DELIVERY,
        SequenceRequestRole.INFLIGHT_DELIVERY,
    ),
}


def step_roles(steps: tuple[SequenceStep, ...]) -> tuple[SequenceRequestRole, ...]:
    return tuple(role for step in steps for role in _STEP_ROLES[step])


def _allowed_next(prefix: tuple[SequenceStep, ...], step: SequenceStep) -> bool:
    captured = any(item in _CAPTURE_STEPS for item in prefix)
    crash_open = SequenceStep.CRASH_AT_VALUE in prefix and SequenceStep.REDELIVER not in prefix
    if step in _CAPTURE_STEPS:
        return not captured
    if step == SequenceStep.REDELIVER:
        return crash_open
    if step == SequenceStep.DUPLICATE:
        return captured and not crash_open
    # Razorpay reports one authorization and one browser return for a payment.
    return step not in prefix


def is_settled(steps: tuple[SequenceStep, ...]) -> bool:
    """A settled sequence reported the payment as captured and left no crash unrecovered."""

    if not any(item in _CAPTURE_STEPS for item in steps):
        return False
    return SequenceStep.CRASH_AT_VALUE not in steps or SequenceStep.REDELIVER in steps


def is_valid_sequence(steps: tuple[SequenceStep, ...]) -> bool:
    return all(_allowed_next(steps[:index], step) for index, step in enumerate(steps))


def delivery_count(steps: tuple[SequenceStep, ...]) -> int:
    """How many requests a sequence sends. An in-flight duplicate is one step but two."""

    return len(step_roles(steps))


def enumerate_sequences(
    allowed: frozenset[SequenceStep], max_deliveries: int
) -> Iterator[tuple[SequenceStep, ...]]:
    """Yield settled sequences with the fewest deliveries first, always in the same order."""

    order = tuple(step for step in SequenceStep if step in allowed)
    levels: list[list[tuple[SequenceStep, ...]]] = [[()]]
    for count in range(1, max_deliveries + 1):
        level = [
            (*prefix, step)
            for step in order
            if count >= delivery_count((step,))
            for prefix in levels[count - delivery_count((step,))]
            if _allowed_next(prefix, step)
        ]
        level.sort(key=lambda item: tuple(order.index(step) for step in item))
        levels.append(level)
        yield from (item for item in level if is_settled(item))


def _suffix(execution_id: ScenarioExecutionId) -> str:
    return hashlib.sha256(execution_id.encode("ascii")).hexdigest()[:20]


def sequence_payment_id(execution_id: ScenarioExecutionId) -> str:
    return f"pay_{_suffix(execution_id)}"


def sequence_order_id(execution_id: ScenarioExecutionId) -> str:
    """The order in the signed webhook, also given to the worker as its server order."""

    return f"order_{_suffix(execution_id)}"


@dataclass(frozen=True, repr=False)
class PreparedSequenceRequest:
    role: SequenceRequestRole
    headers: dict[str, str]
    content: bytes | None
    params: dict[str, str] | None

    def __repr__(self) -> str:
        return f"PreparedSequenceRequest({self.role.value}, <redacted request material>)"


@dataclass(frozen=True, repr=False)
class PreparedSequence:
    steps: tuple[SequenceStep, ...]
    requests: tuple[PreparedSequenceRequest, ...]
    input_reference: PaymentSequenceInputReference

    def __repr__(self) -> str:
        return "PreparedSequence(<redacted request material>)"


def prepare_sequence(
    *,
    execution_id: ScenarioExecutionId,
    steps: tuple[SequenceStep, ...],
    webhook_path: str,
    webhook_secret: str,
    callback_path: str | None = None,
    callback_binding: CheckoutRequestBinding | None = None,
    checkout_secret: str | None = None,
) -> PreparedSequence:
    """Render every request for one payment. Repeat deliveries reuse the same signed event."""

    if not steps or not is_valid_sequence(steps):
        raise ValueError("payment sequence is not valid")
    payment_id = sequence_payment_id(execution_id)
    order_id = sequence_order_id(execution_id)
    requests: list[PreparedSequenceRequest] = []
    references: list[PaymentSequenceRequestReference] = []
    for role in step_roles(steps):
        params: dict[str, str] | None = None
        content: bytes | None
        if role == SequenceRequestRole.BROWSER_CALLBACK:
            if callback_path is None or callback_binding is None or not checkout_secret:
                raise ValueError("a callback step requires exact Checkout request authority")
            rendered, material = render_checkout_request(
                callback_binding,
                {
                    "razorpay_payment_id": payment_id,
                    "razorpay_order_id": order_id,
                    "razorpay_signature": sign_checkout_payment(
                        order_id, payment_id, checkout_secret
                    ),
                },
            )
            headers, content, params = rendered.headers, rendered.content, rendered.params
        else:
            authorized = role == SequenceRequestRole.AUTHORIZED_DELIVERY
            prepared = prepare_payment_webhook_event(
                execution_id=execution_id,
                path=webhook_path,
                secret=webhook_secret,
                event="payment.authorized" if authorized else "payment.captured",
                event_id_suffix="a" if authorized else "c",
            )
            headers, content = prepared.headers, prepared.raw_body
            material = prepared.raw_body_fingerprint
        requests.append(PreparedSequenceRequest(role, headers, content, params))
        references.append(
            PaymentSequenceRequestReference(role=role, request_material_fingerprint=material)
        )
    return PreparedSequence(
        steps=steps,
        requests=tuple(requests),
        input_reference=PaymentSequenceInputReference(
            payment_context_fingerprint=fingerprint_json(
                {
                    "payment_id": payment_id,
                    "server_order_id_fingerprint": sha256_digest(order_id.encode("utf-8")),
                }
            ),
            steps=steps,
            webhook_path=webhook_path,
            callback_path=callback_path if SequenceStep.CALLBACK in steps else None,
            requests=tuple(references),
        ),
    )


@dataclass(frozen=True)
class SequenceRequestObservation:
    role: SequenceRequestRole
    summary: CustomerTargetObservationSummary
    fault: ValueFaultObservation | None = None


@dataclass(frozen=True)
class SequenceJudgement:
    result: VerificationResultState
    tier: EvidenceTier | None
    reason: ScenarioResultReasonCode
    outcome: SequenceOutcomeEvidence


def _accepted(summary: CustomerTargetObservationSummary) -> bool:
    return summary.http_status_code is not None and 200 <= summary.http_status_code < 300


def judge_sequence(
    observations: tuple[SequenceRequestObservation, ...],
    *,
    probe_required: bool,
    probe_count: int | None,
    overlap: InflightOverlap | None,
    delivery_proven: bool = False,
) -> SequenceJudgement:
    """Reduce one completed, settled sequence to a verdict.

    ``delivery_proven`` says a plain captured delivery is already known to produce
    value, so ending with none is a loss rather than an input StateGuard got wrong.
    A crash or hold at the value target proves the same thing for its own sequence.
    """

    returned = sum(item.summary.returned_normally_count for item in observations)
    delivered = probe_count if probe_required and probe_count is not None else returned
    outcome = SequenceOutcomeEvidence(
        measure=ValueMeasure.EFFECT_PROBE if probe_required else ValueMeasure.TARGET_RETURNS,
        delivered_count=delivered if not probe_required or probe_count is not None else None,
        target_returned_count=returned,
        overlap=overlap,
    )

    def unverified(reason: ScenarioResultReasonCode) -> SequenceJudgement:
        return SequenceJudgement(VerificationResultState.UNVERIFIED, None, reason, outcome)

    def verified(
        result: VerificationResultState, reason: ScenarioResultReasonCode
    ) -> SequenceJudgement:
        return SequenceJudgement(result, EvidenceTier.E3_DYNAMIC_VERIFIED, reason, outcome)

    if any(len(item.summary.request_received_sequences) != 1 for item in observations):
        return unverified(ScenarioResultReasonCode.REQUEST_LIFECYCLE_UNPROVEN)
    for item in observations:
        if item.role == SequenceRequestRole.CRASHED_DELIVERY and (
            item.fault is None or item.fault.terminated_sequence is None
        ):
            return unverified(ScenarioResultReasonCode.VALUE_FAULT_NOT_REACHED)
        if item.role == SequenceRequestRole.HELD_DELIVERY and (
            item.fault is None or item.fault.hold_released_sequence is None
        ):
            return unverified(ScenarioResultReasonCode.VALUE_FAULT_NOT_REACHED)
    if overlap is None and any(
        item.role == SequenceRequestRole.INFLIGHT_DELIVERY for item in observations
    ):
        return unverified(ScenarioResultReasonCode.INFLIGHT_OVERLAP_UNPROVEN)
    if probe_required and probe_count is None:
        return unverified(ScenarioResultReasonCode.EFFECT_PROBE_UNAVAILABLE)
    if delivered > 1:
        return verified(
            VerificationResultState.VERIFIED_FAIL,
            ScenarioResultReasonCode.SEQUENCE_DELIVERED_VALUE_MULTIPLE_TIMES,
        )

    completed = tuple(
        item for item in observations if item.role != SequenceRequestRole.CRASHED_DELIVERY
    )
    for item in completed:
        summary = item.summary
        if len(summary.response_completed_sequences) != 1 or summary.request_aborted_sequences:
            return unverified(ScenarioResultReasonCode.REQUEST_LIFECYCLE_UNPROVEN)
        if summary.exception_escaped_count or (
            summary.entered_count != summary.returned_normally_count
        ):
            return unverified(ScenarioResultReasonCode.TARGET_TERMINAL_UNPROVEN)
        # An in-flight duplicate may be refused, and an authorization may be ignored.
        # Any other refusal means Razorpay would retry, so nothing is settled yet.
        if item.role not in {
            SequenceRequestRole.INFLIGHT_DELIVERY,
            SequenceRequestRole.AUTHORIZED_DELIVERY,
        } and not _accepted(summary):
            return unverified(ScenarioResultReasonCode.SEQUENCE_REQUEST_NOT_ACCEPTED)
    if delivered == 1:
        return verified(
            VerificationResultState.VERIFIED_PASS,
            ScenarioResultReasonCode.SEQUENCE_DELIVERED_VALUE_ONCE,
        )
    if returned:
        # The target finished but the probe saw nothing: the probe cannot be trusted here.
        return unverified(ScenarioResultReasonCode.EFFECT_PROBE_UNAVAILABLE)
    crashed_at_value = any(
        item.role == SequenceRequestRole.CRASHED_DELIVERY for item in observations
    )
    if delivery_proven or crashed_at_value:
        return verified(
            VerificationResultState.VERIFIED_FAIL,
            ScenarioResultReasonCode.SEQUENCE_NEVER_DELIVERED_VALUE,
        )
    return unverified(ScenarioResultReasonCode.NORMAL_INPUT_PRECONDITION_UNPROVEN)
