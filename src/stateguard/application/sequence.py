"""Run one payment event sequence against managed merchant workers.

A sequence uses one worker, or two when it crashes a worker or overlaps two
deliveries. Every failure to observe something exactly ends as unproven evidence.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from stateguard.applicability.contracts import (
    NormalControlInstance,
    ScenarioApplicabilityArtifact,
    ScenarioId,
    ScenarioInstance,
)
from stateguard.application.applicability import ApplicabilityUseCaseResult, analyze_applicability
from stateguard.application.effect_probe import EffectProbeState, resolve_effect_probe
from stateguard.application.failure_lab import (
    CHECKOUT_SECRET_CHILD_NAME,
    SERVER_ORDER_CHILD_NAME,
    WEBHOOK_SECRET_CHILD_NAME,
    build_scenario_result,
    capability_is_sufficient,
    early_applicability_result,
)
from stateguard.application.runtime import RuntimeSessionOpenResult, open_runtime_session
from stateguard.contracts.common import (
    NormalControlId,
    RuntimeRequestId,
    ScenarioExecutionId,
    ScenarioInstanceId,
    Sha256Digest,
)
from stateguard.contracts.config import ManagedRuntimeConfig, StateGuardConfig
from stateguard.contracts.identity import assertion_id, new_scenario_execution_id
from stateguard.failure_lab.contracts import (
    CompanionSessionReference,
    InflightOverlap,
    PaymentSequenceInputReference,
    ScenarioAuthorityReference,
    ScenarioExecutionResult,
    ScenarioRequestObservation,
    ScenarioResultReasonCode,
    SequenceOutcomeEvidence,
    SequenceRequestRole,
    SequenceStep,
    ValueFaultObservation,
    VerificationResultState,
)
from stateguard.failure_lab.sequence import (
    SG09_DEFINITION_FINGERPRINT,
    SG09_SEQUENCES,
    SG10_DEFINITION_FINGERPRINT,
    SG10_SEQUENCE,
    SG11_DEFINITION_FINGERPRINT,
    SG11_SEQUENCE,
    PreparedSequence,
    PreparedSequenceRequest,
    SequenceJudgement,
    SequenceRequestObservation,
    judge_sequence,
    prepare_sequence,
    sequence_order_id,
    sequence_payment_id,
)
from stateguard.failure_lab.sg01 import summarize_observations
from stateguard.runtime.contracts import (
    IngressRuntimeBinding,
    ManagedValueFault,
    RuntimeCapabilityReasonCode,
    RuntimeObservationEvent,
    RuntimeObservationKind,
    RuntimeObservationTranscript,
    RuntimeTranscriptMismatchError,
    validate_observation_transcript,
)
from stateguard.runtime.session import ManagedRuntimeSession, RuntimeSessionError
from stateguard.workspace.config import load_config

_CUSTOMER_KINDS = frozenset(
    {
        RuntimeObservationKind.CUSTOMER_VALUE_ENTERED,
        RuntimeObservationKind.CUSTOMER_VALUE_RETURNED_NORMALLY,
        RuntimeObservationKind.CUSTOMER_VALUE_EXCEPTION_ESCAPED,
        RuntimeObservationKind.CUSTOMER_VALUE_HOLD_STARTED,
        RuntimeObservationKind.CUSTOMER_VALUE_HOLD_RELEASED,
        RuntimeObservationKind.CUSTOMER_VALUE_PROCESS_TERMINATED,
    }
)
# How long a duplicate may run while the first delivery is held. A duplicate that is
# still waiting afterwards is blocked by the merchant's own locking.
_OVERLAP_WINDOW_SECONDS = 1.0


@dataclass(frozen=True)
class SequenceContext:
    """Everything a sequence needs that stays the same between sequences."""

    repository_root: Path
    config_path: Path
    config: StateGuardConfig
    analyzed: ApplicabilityUseCaseResult
    webhook_control: NormalControlInstance
    callback_control: NormalControlInstance | None
    webhook_secret: str
    checkout_secret: str | None
    server_order_host_name: str | None
    probe: EffectProbeState

    @property
    def applicability(self) -> ScenarioApplicabilityArtifact:
        return self.analyzed.artifact


@dataclass(frozen=True)
class DispatchedRequest:
    request_id: RuntimeRequestId
    role: SequenceRequestRole
    control_id: NormalControlId
    binding: IngressRuntimeBinding
    status_code: int | None


@dataclass
class _Worker:
    opened: RuntimeSessionOpenResult
    session: ManagedRuntimeSession
    requests: list[DispatchedRequest] = field(default_factory=list)
    transcript: RuntimeObservationTranscript | None = None


@dataclass(frozen=True)
class WorkerEvidence:
    capability_fingerprint: Sha256Digest
    transcript: RuntimeObservationTranscript
    requests: tuple[DispatchedRequest, ...]


@dataclass(frozen=True)
class SequenceTrial:
    """The complete observed outcome of one sequence, or why there is none."""

    judgement: SequenceJudgement | None
    failure: ScenarioResultReasonCode | None
    input_reference: PaymentSequenceInputReference | None
    workers: tuple[WorkerEvidence, ...]
    observations: tuple[ScenarioRequestObservation, ...]
    diagnostics: tuple[RuntimeCapabilityReasonCode, ...]


class _SequenceFailure(Exception):
    def __init__(
        self,
        reason: ScenarioResultReasonCode,
        diagnostic: RuntimeCapabilityReasonCode | None = None,
    ) -> None:
        super().__init__(reason.value)
        self.reason = reason
        self.diagnostic = diagnostic


def _host_value(config: ManagedRuntimeConfig, child_name: str) -> str | None:
    host_name = config.env_from_host.get(child_name)
    return os.environ.get(host_name) or None if host_name is not None else None


def build_sequence_context(
    repository_root: Path,
    config_path: Path,
    *,
    analyzed: ApplicabilityUseCaseResult,
    webhook_control_id: NormalControlId,
    callback_control_id: NormalControlId | None,
) -> SequenceContext | ScenarioResultReasonCode:
    """Collect current authority and test secrets, or name exactly what is missing."""

    config = load_config(config_path)
    if not isinstance(config.runtime, ManagedRuntimeConfig):
        return ScenarioResultReasonCode.RUNTIME_MODE_UNSUPPORTED
    controls = {item.control_id: item for item in analyzed.artifact.normal_controls}
    webhook = controls.get(webhook_control_id)
    callback = controls.get(callback_control_id) if callback_control_id is not None else None
    if webhook is None or (callback_control_id is not None and callback is None):
        return ScenarioResultReasonCode.AUTHORITY_MISMATCH
    webhook_secret = _host_value(config.runtime, WEBHOOK_SECRET_CHILD_NAME)
    if webhook_secret is None:
        return ScenarioResultReasonCode.WEBHOOK_SECRET_UNAVAILABLE
    checkout_secret = _host_value(config.runtime, CHECKOUT_SECRET_CHILD_NAME)
    server_order_host_name = config.runtime.env_from_host.get(SERVER_ORDER_CHILD_NAME)
    if callback is not None:
        if checkout_secret is None:
            return ScenarioResultReasonCode.CHECKOUT_SECRET_UNAVAILABLE
        if server_order_host_name is None:
            return ScenarioResultReasonCode.SERVER_ORDER_CONTROL_UNAVAILABLE
    probe = resolve_effect_probe(config, analyzed.snapshot.source_index)
    if probe.stale:
        return ScenarioResultReasonCode.EFFECT_PROBE_STALE
    return SequenceContext(
        repository_root=repository_root,
        config_path=config_path,
        config=config,
        analyzed=analyzed,
        webhook_control=webhook,
        callback_control=callback,
        webhook_secret=webhook_secret,
        checkout_secret=checkout_secret,
        server_order_host_name=server_order_host_name,
        probe=probe,
    )


class _SequenceRunner:
    def __init__(self, context: SequenceContext, execution_id: ScenarioExecutionId) -> None:
        self.context = context
        self.execution_id = execution_id
        self.workers: list[_Worker] = []
        self.overlap: InflightOverlap | None = None

    def open_worker(self) -> _Worker:
        # A fresh order per sequence keeps merchants that deduplicate by order from
        # recognising an earlier sequence.
        overrides: Mapping[str, str] = (
            {self.context.server_order_host_name: sequence_order_id(self.execution_id)}
            if self.context.server_order_host_name is not None
            else {}
        )
        try:
            opened = open_runtime_session(
                self.context.repository_root,
                self.context.config_path,
                generated_at=datetime.now(UTC),
                host_environment_overrides=overrides,
                analyzed=self.context.analyzed,
                effect_probe=self.context.probe.plan,
            )
        except (OSError, ValueError) as exc:
            raise _SequenceFailure(ScenarioResultReasonCode.RUNTIME_SESSION_UNAVAILABLE) from exc
        if not isinstance(opened.session, ManagedRuntimeSession):
            diagnostics = opened.artifact.diagnostics
            raise _SequenceFailure(
                ScenarioResultReasonCode.RUNTIME_SESSION_UNAVAILABLE,
                diagnostics[0].code if diagnostics else None,
            )
        worker = _Worker(opened=opened, session=opened.session)
        self.workers.append(worker)
        controls = [self.context.webhook_control]
        if self.context.callback_control is not None:
            controls.append(self.context.callback_control)
        if not all(capability_is_sufficient(opened, item.control_id) for item in controls):
            raise _SequenceFailure(ScenarioResultReasonCode.RUNTIME_CAPABILITY_INSUFFICIENT)
        if (
            opened.artifact.capability_fingerprint
            != self.workers[0].opened.artifact.capability_fingerprint
        ):
            raise _SequenceFailure(ScenarioResultReasonCode.STALE_APPLICABILITY_AUTHORITY)
        return worker

    def binding(self, worker: _Worker, control: NormalControlInstance) -> IngressRuntimeBinding:
        return next(
            item.target.ingress
            for item in worker.opened.artifact.customer_values
            if item.target.normal_control_id == control.control_id
        )

    def prepare(self, worker: _Worker, steps: tuple[SequenceStep, ...]) -> PreparedSequence:
        callback = self.context.callback_control
        callback_ingress = (
            self.binding(worker, callback)
            if callback is not None and SequenceStep.CALLBACK in steps
            else None
        )
        try:
            return prepare_sequence(
                execution_id=self.execution_id,
                steps=steps,
                webhook_path=self.binding(worker, self.context.webhook_control).effective_path,
                webhook_secret=self.context.webhook_secret,
                callback_path=callback_ingress.effective_path if callback_ingress else None,
                callback_binding=(
                    callback_ingress.checkout_request_binding if callback_ingress else None
                ),
                checkout_secret=self.context.checkout_secret,
            )
        except ValueError as exc:
            raise _SequenceFailure(ScenarioResultReasonCode.AUTHORITY_MISMATCH) from exc

    def _control(self, request: PreparedSequenceRequest) -> NormalControlInstance:
        if request.role != SequenceRequestRole.BROWSER_CALLBACK:
            return self.context.webhook_control
        assert self.context.callback_control is not None
        return self.context.callback_control

    def send(
        self,
        worker: _Worker,
        request: PreparedSequenceRequest,
        value_fault: ManagedValueFault | None = None,
    ) -> None:
        control = self._control(request)
        binding = self.binding(worker, control)
        status_code: int | None
        if value_fault == ManagedValueFault.TERMINATE_PROCESS_AT_ENTRY:
            crashed = worker.session.request_with_termination(
                binding, headers=request.headers, content=request.content, params=request.params
            )
            request_id, status_code = crashed.request_id, crashed.status_code
        else:
            answered = worker.session.request(
                binding,
                headers=request.headers,
                content=request.content,
                params=request.params,
                value_fault=value_fault,
            )
            request_id, status_code = answered.request_id, answered.response.status_code
        worker.requests.append(
            DispatchedRequest(request_id, request.role, control.control_id, binding, status_code)
        )

    def send_overlapping(
        self,
        worker: _Worker,
        held: PreparedSequenceRequest,
        duplicate: PreparedSequenceRequest,
    ) -> None:
        """Deliver ``duplicate`` to a second worker while ``held`` is inside the target."""

        second = self.open_worker()
        errors: list[RuntimeSessionError] = []

        def start(action: Callable[[], None]) -> tuple[threading.Thread, threading.Event]:
            finished = threading.Event()

            def run() -> None:
                try:
                    action()
                except RuntimeSessionError as exc:
                    errors.append(exc)
                finally:
                    finished.set()

            thread = threading.Thread(target=run, name="stateguard-sequence-request")
            thread.start()
            return thread, finished

        threads: list[threading.Thread] = []
        try:
            thread, held_finished = start(
                lambda: self.send(worker, held, ManagedValueFault.HOLD_AT_ENTRY)
            )
            threads.append(thread)
            timeout = worker.session.request_timeout
            if worker.session.wait_until_held(held_finished, timeout):
                thread, duplicate_finished = start(lambda: self.send(second, duplicate))
                threads.append(thread)
                if second.session.wait_until_received(timeout / 4):
                    completed = duplicate_finished.wait(min(_OVERLAP_WINDOW_SECONDS, timeout / 4))
                    self.overlap = (
                        InflightOverlap.COMPLETED_DURING_HOLD
                        if completed
                        else InflightOverlap.WAITED_DURING_HOLD
                    )
        finally:
            worker.session.release_hold()
            for thread in threads:
                thread.join()
        if errors:
            raise errors[0]
        if len(threads) == 1:
            # The first delivery finished without reaching the value target.
            raise _SequenceFailure(ScenarioResultReasonCode.VALUE_FAULT_NOT_REACHED)

    def close(self) -> None:
        for worker in self.workers:
            if worker.transcript is None:
                try:
                    worker.transcript = worker.session.close(
                        worker.opened.artifact.capability_fingerprint
                    )
                except (OSError, ValueError):
                    worker.transcript = None

    def run(self, steps: tuple[SequenceStep, ...]) -> tuple[PreparedSequence, int | None]:
        worker = self.open_worker()
        prepared = self.prepare(worker, steps)
        pending = list(prepared.requests)
        for step in steps:
            if step == SequenceStep.CRASH_AT_VALUE:
                self.send(worker, pending.pop(0), ManagedValueFault.TERMINATE_PROCESS_AT_ENTRY)
                if worker.requests[-1].status_code is not None:
                    raise _SequenceFailure(ScenarioResultReasonCode.VALUE_FAULT_NOT_REACHED)
                worker = self.open_worker()
            elif step == SequenceStep.INFLIGHT_DUPLICATE:
                self.send_overlapping(worker, pending.pop(0), pending.pop(0))
            else:
                self.send(worker, pending.pop(0))
        probe_count = (
            worker.session.measure_effect(sequence_payment_id(self.execution_id))
            if self.context.probe.plan is not None
            else None
        )
        return prepared, probe_count


def _worker_is_exact(evidence: WorkerEvidence, opened: RuntimeSessionOpenResult) -> bool:
    """Every observation must belong to a request this sequence sent to this worker."""

    try:
        validate_observation_transcript(opened.artifact, evidence.transcript)
    except RuntimeTranscriptMismatchError:
        return False
    expected = {item.request_id: item for item in evidence.requests}
    events = evidence.transcript.events
    if len(expected) != len(evidence.requests) or {i.request_id for i in events} != set(expected):
        return False
    return all(
        event.ingress_node_id == expected[event.request_id].binding.ingress_node_id
        and event.route_registration_id == expected[event.request_id].binding.route_registration_id
        and (
            event.kind not in _CUSTOMER_KINDS
            or event.normal_control_id == expected[event.request_id].control_id
        )
        for event in events
    )


def _fault_observation(
    events: tuple[RuntimeObservationEvent, ...], request_id: RuntimeRequestId
) -> ValueFaultObservation | None:
    sequences = {item.kind: item.sequence for item in events if item.request_id == request_id}
    terminated = sequences.get(RuntimeObservationKind.CUSTOMER_VALUE_PROCESS_TERMINATED)
    started = sequences.get(RuntimeObservationKind.CUSTOMER_VALUE_HOLD_STARTED)
    if terminated is None and started is None:
        return None
    return ValueFaultObservation(
        terminated_sequence=terminated,
        hold_started_sequence=started,
        hold_released_sequence=sequences.get(RuntimeObservationKind.CUSTOMER_VALUE_HOLD_RELEASED),
    )


def _overlap_is_ordered(workers: tuple[WorkerEvidence, ...]) -> bool:
    """The duplicate must arrive strictly between the hold starting and ending."""

    if len(workers) != 2:
        return False
    held = {item.kind: item.observed_at_ns for item in workers[0].transcript.events}
    started = held.get(RuntimeObservationKind.CUSTOMER_VALUE_HOLD_STARTED)
    released = held.get(RuntimeObservationKind.CUSTOMER_VALUE_HOLD_RELEASED)
    received = next(
        (
            item.observed_at_ns
            for item in workers[1].transcript.events
            if item.kind == RuntimeObservationKind.REQUEST_RECEIVED
        ),
        None,
    )
    return (
        started is not None
        and released is not None
        and received is not None
        and started < received < released
    )


def run_sequence(
    context: SequenceContext,
    steps: tuple[SequenceStep, ...],
    *,
    execution_id: ScenarioExecutionId | None = None,
    delivery_proven: bool = False,
) -> SequenceTrial:
    """Run one sequence for one new payment and judge only what was observed."""

    runner = _SequenceRunner(context, execution_id or new_scenario_execution_id())
    prepared: PreparedSequence | None = None
    probe_count: int | None = None
    failure: ScenarioResultReasonCode | None = None
    diagnostics: set[RuntimeCapabilityReasonCode] = set()
    try:
        prepared, probe_count = runner.run(steps)
    except _SequenceFailure as exc:
        failure = exc.reason
        if exc.diagnostic is not None:
            diagnostics.add(exc.diagnostic)
    except RuntimeSessionError as exc:
        failure = ScenarioResultReasonCode.REQUEST_EXECUTION_FAILED
        diagnostics.add(exc.reason)
    finally:
        runner.close()

    workers = tuple(
        WorkerEvidence(
            capability_fingerprint=item.opened.artifact.capability_fingerprint,
            transcript=item.transcript,
            requests=tuple(item.requests),
        )
        for item in runner.workers
        if item.transcript is not None
    )
    for evidence in workers:
        diagnostics.update(evidence.transcript.diagnostics)

    def failed(reason: ScenarioResultReasonCode) -> SequenceTrial:
        return SequenceTrial(
            judgement=None,
            failure=reason,
            input_reference=prepared.input_reference if prepared is not None else None,
            workers=workers,
            observations=(),
            diagnostics=tuple(sorted(diagnostics)),
        )

    if failure is not None or prepared is None:
        return failed(failure or ScenarioResultReasonCode.REQUEST_EXECUTION_FAILED)
    if len(workers) != len(runner.workers) or not all(
        _worker_is_exact(evidence, worker.opened)
        for evidence, worker in zip(workers, runner.workers, strict=True)
    ):
        return failed(ScenarioResultReasonCode.TRANSCRIPT_UNTRUSTWORTHY)

    observations: list[ScenarioRequestObservation] = []
    judged: list[SequenceRequestObservation] = []
    for evidence in workers:
        for request in evidence.requests:
            summary = summarize_observations(
                evidence.transcript.events,
                request_id=request.request_id,
                normal_control_id=request.control_id,
                http_status_code=request.status_code,
            )
            fault = _fault_observation(evidence.transcript.events, request.request_id)
            observations.append(
                ScenarioRequestObservation(
                    request_id=request.request_id, observations=summary, value_fault=fault
                )
            )
            judged.append(SequenceRequestObservation(request.role, summary, fault))
    # Observations are grouped by worker, so the one sent to the second worker comes last.
    inflight = SequenceRequestRole.INFLIGHT_DELIVERY
    sent = tuple(item.role for item in prepared.requests)
    expected = (*(i for i in sent if i != inflight), *(i for i in sent if i == inflight))
    if tuple(item.role for item in judged) != expected:
        return failed(ScenarioResultReasonCode.AUTHORITY_MISMATCH)
    overlap = runner.overlap if _overlap_is_ordered(workers) else None
    judgement = judge_sequence(
        tuple(judged),
        probe_required=context.probe.plan is not None,
        probe_count=probe_count,
        overlap=overlap,
        delivery_proven=delivery_proven,
    )
    return SequenceTrial(
        judgement=judgement,
        failure=None,
        input_reference=prepared.input_reference,
        workers=workers,
        observations=tuple(observations),
        diagnostics=tuple(sorted(diagnostics)),
    )


def _scenario_sequences(
    scenario_id: ScenarioId, instance: ScenarioInstance
) -> tuple[tuple[str, tuple[SequenceStep, ...]], ...]:
    if scenario_id == ScenarioId.SG_09:
        return tuple((item.key, SG09_SEQUENCES[item.key]) for item in instance.assertions)
    steps = SG10_SEQUENCE if scenario_id == ScenarioId.SG_10 else SG11_SEQUENCE
    return tuple((item.key, steps) for item in instance.assertions)


_DEFINITIONS = {
    ScenarioId.SG_09: SG09_DEFINITION_FINGERPRINT,
    ScenarioId.SG_10: SG10_DEFINITION_FINGERPRINT,
    ScenarioId.SG_11: SG11_DEFINITION_FINGERPRINT,
}


def execute_sequence_scenario(
    repository_root: Path,
    config_path: Path,
    *,
    scenario_id: ScenarioId,
    scenario_instance_id: ScenarioInstanceId,
    expected_applicability_fingerprint: Sha256Digest,
    generated_at: datetime | None = None,
) -> tuple[ScenarioExecutionResult, ...]:
    """Execute SG-09, SG-10 or SG-11: one independent sequence per assertion."""

    timestamp = generated_at or datetime.now(UTC)
    analyzed = analyze_applicability(repository_root, config_path, generated_at=timestamp)
    applicability = analyzed.artifact
    instance = next(
        (
            item
            for scenario in applicability.scenarios
            if scenario.scenario_id == scenario_id
            for item in scenario.instances
            if item.instance_id == scenario_instance_id
        ),
        None,
    )
    if instance is None:
        raise ValueError("payment-sequence scenario instance is not current")

    results: list[ScenarioExecutionResult] = []
    context: SequenceContext | ScenarioResultReasonCode | None = None
    for assertion, (key, steps) in zip(
        instance.assertions, _scenario_sequences(scenario_id, instance), strict=True
    ):
        execution_id = new_scenario_execution_id()
        authority = ScenarioAuthorityReference(
            applicability_fingerprint=applicability.applicability_fingerprint,
            scenario_instance_id=scenario_instance_id,
            normal_control_id=instance.normal_control_id,
        )
        state = VerificationResultState.UNVERIFIED
        reason: ScenarioResultReasonCode | None = None
        trial: SequenceTrial | None = None
        early = early_applicability_result(assertion.state)
        if applicability.applicability_fingerprint != expected_applicability_fingerprint:
            reason = ScenarioResultReasonCode.STALE_APPLICABILITY_AUTHORITY
        elif early is not None:
            state, reason = early
        elif instance.normal_control_id is None:
            reason = ScenarioResultReasonCode.AUTHORITY_MISMATCH
        else:
            context = context or build_sequence_context(
                repository_root,
                config_path,
                analyzed=analyzed,
                webhook_control_id=instance.normal_control_id,
                callback_control_id=instance.companion_control_id,
            )
            if isinstance(context, ScenarioResultReasonCode):
                reason = context
            else:
                trial = run_sequence(context, steps, execution_id=execution_id)
                reason = trial.failure
        outcome: SequenceOutcomeEvidence | None = None
        tier = None
        if trial is not None:
            authority = _trial_authority(authority, trial)
            if trial.judgement is not None:
                state = trial.judgement.result
                tier = trial.judgement.tier
                reason = trial.judgement.reason
                outcome = trial.judgement.outcome
        assert reason is not None
        results.append(
            build_scenario_result(
                generated_at=timestamp,
                execution_id=execution_id,
                scenario_id=scenario_id,
                scenario_definition_fingerprint=_DEFINITIONS[scenario_id],
                assertion=assertion_id(scenario_instance_id, key),
                authority=authority,
                result=state,
                reason=reason,
                evidence_tier=tier,
                input_reference=trial.input_reference if trial is not None else None,
                request_observations=trial.observations if trial is not None else (),
                runtime_diagnostics=trial.diagnostics if trial is not None else (),
                sequence_outcome=outcome,
            )
        )
    return tuple(results)


# Reasons that call a repeated target entry a failure. An idempotent target can be
# entered again without delivering again, so a confirmed probe decides these instead.
_ENTRY_COUNT_SEQUENCES: Mapping[ScenarioResultReasonCode, tuple[SequenceStep, ...]] = {
    ScenarioResultReasonCode.EXACT_TARGET_ENTERED_MULTIPLE_TIMES: (SequenceStep.CAPTURED,),
    ScenarioResultReasonCode.WEBHOOK_ONLY_TARGET_ENTERED_MULTIPLE_TIMES: (SequenceStep.CAPTURED,),
    ScenarioResultReasonCode.NORMAL_CONTROL_MULTIPLE_TARGET_ENTRIES: (
        SequenceStep.CAPTURED,
        SequenceStep.DUPLICATE,
    ),
    ScenarioResultReasonCode.DUPLICATE_DELIVERY_ADDED_TARGET_ENTRY: (
        SequenceStep.CAPTURED,
        SequenceStep.DUPLICATE,
    ),
    # SG-03 only rewrites the response after the merchant has finished, so the merchant
    # itself receives these same two deliveries.
    ScenarioResultReasonCode.INITIAL_DELIVERY_MULTIPLE_TARGET_ENTRIES: (
        SequenceStep.CAPTURED,
        SequenceStep.DUPLICATE,
    ),
    ScenarioResultReasonCode.MODELED_RETRY_ADDED_TARGET_ENTRY: (
        SequenceStep.CAPTURED,
        SequenceStep.DUPLICATE,
    ),
    ScenarioResultReasonCode.OUT_OF_ORDER_CONTROL_MULTIPLE_TARGET_ENTRIES: (
        SequenceStep.CAPTURED,
        SequenceStep.AUTHORIZED,
    ),
    ScenarioResultReasonCode.STALE_AUTHORIZED_ADDED_TARGET_ENTRY: (
        SequenceStep.CAPTURED,
        SequenceStep.AUTHORIZED,
    ),
}


def remeasure_with_effect_probe(
    repository_root: Path,
    config_path: Path,
    analyzed: ApplicabilityUseCaseResult,
    result: ScenarioExecutionResult,
) -> ScenarioExecutionResult:
    """Recheck an entry-count failure against delivered value when a probe is confirmed.

    The failure stands if the probe also counts more than one delivery. Without a
    usable measurement it is no longer proven, so it becomes UNVERIFIED, never PASS.
    """

    steps = _ENTRY_COUNT_SEQUENCES.get(result.reason)
    config = load_config(config_path)
    if (
        steps is None
        or result.result != VerificationResultState.VERIFIED_FAIL
        or result.authority.normal_control_id is None
        or config.semantics is None
        or config.semantics.effect_probe is None
    ):
        return result
    execution_id = new_scenario_execution_id()
    base = ScenarioAuthorityReference(
        applicability_fingerprint=result.authority.applicability_fingerprint,
        scenario_instance_id=result.authority.scenario_instance_id,
        normal_control_id=result.authority.normal_control_id,
    )
    context = build_sequence_context(
        repository_root,
        config_path,
        analyzed=analyzed,
        webhook_control_id=result.authority.normal_control_id,
        callback_control_id=None,
    )
    trial = (
        run_sequence(context, steps, execution_id=execution_id)
        if isinstance(context, SequenceContext)
        else None
    )
    judgement = trial.judgement if trial is not None else None
    if judgement is not None and judgement.result == VerificationResultState.VERIFIED_FAIL:
        return result
    if judgement is not None:
        reason = judgement.reason
    elif trial is not None:
        reason = trial.failure or ScenarioResultReasonCode.EFFECT_PROBE_UNAVAILABLE
    else:
        assert isinstance(context, ScenarioResultReasonCode)
        reason = context
    return build_scenario_result(
        generated_at=result.generated_at,
        execution_id=execution_id,
        scenario_id=result.scenario_id,
        scenario_definition_fingerprint=result.scenario_definition_fingerprint,
        assertion=result.assertion_id,
        authority=_trial_authority(base, trial) if trial is not None else base,
        result=judgement.result if judgement is not None else VerificationResultState.UNVERIFIED,
        reason=reason,
        evidence_tier=judgement.tier if judgement is not None else None,
        input_reference=trial.input_reference if trial is not None else None,
        request_observations=trial.observations if trial is not None else (),
        runtime_diagnostics=trial.diagnostics if trial is not None else (),
        sequence_outcome=judgement.outcome if judgement is not None else None,
    )


def _trial_authority(
    base: ScenarioAuthorityReference, trial: SequenceTrial
) -> ScenarioAuthorityReference:
    if not trial.workers:
        return base
    primary = trial.workers[0]
    companion = trial.workers[1] if len(trial.workers) > 1 else None
    return ScenarioAuthorityReference(
        applicability_fingerprint=base.applicability_fingerprint,
        scenario_instance_id=base.scenario_instance_id,
        normal_control_id=base.normal_control_id,
        runtime_capability_fingerprint=primary.capability_fingerprint,
        runtime_session_id=primary.transcript.session_id,
        runtime_request_ids=tuple(item.request_id for item in primary.requests),
        transcript_fingerprint=primary.transcript.transcript_fingerprint,
        companion_session=(
            CompanionSessionReference(
                runtime_capability_fingerprint=companion.capability_fingerprint,
                runtime_session_id=companion.transcript.session_id,
                runtime_request_ids=tuple(item.request_id for item in companion.requests),
                transcript_fingerprint=companion.transcript.transcript_fingerprint,
            )
            if companion is not None
            else None
        ),
    )
