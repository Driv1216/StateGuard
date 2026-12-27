"""Explore one merchant: choose the target, run each sequence, publish the evidence."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from stateguard import __version__
from stateguard.applicability.contracts import (
    ApplicabilityState,
    NormalControlInstance,
    ScenarioApplicabilityArtifact,
    ScenarioId,
)
from stateguard.application.applicability import ApplicabilityUseCaseResult, analyze_applicability
from stateguard.application.progress import (
    CancelCheck,
    ProgressEventV1,
    ProgressKind,
    ProgressSink,
    ignore_progress,
    never_cancelled,
)
from stateguard.application.sequence import (
    SequenceContext,
    SequenceTrial,
    build_sequence_context,
    run_sequence,
)
from stateguard.application.verification import validate_unchanged_authority
from stateguard.contracts.config import CrashRecoveryPolicy, WorkerDeploymentPolicy
from stateguard.contracts.identity import (
    fingerprint_json,
    new_exploration_run_id,
    new_scenario_execution_id,
    sha256_digest,
)
from stateguard.explorer.contracts import (
    MAX_DEPTH,
    ExcludedStep,
    ExclusionReason,
    ExplorationAuthority,
    ExplorationRun,
    ExplorationTarget,
    ReplayEvent,
    ReplayRequest,
    ReplaySource,
    ReplayWorker,
    SequenceTrialRecord,
    TrialState,
    derive_counterexamples,
    derive_outcome,
)
from stateguard.explorer.search import plan_sequences, search
from stateguard.failure_lab.contracts import (
    ScenarioResultReasonCode,
    SequenceStep,
    VerificationResultState,
)
from stateguard.graph.contracts import PaymentIngressDetails
from stateguard.rules.razorpay import razorpay_rule_catalog_fingerprint
from stateguard.workspace.config import load_config
from stateguard.workspace.exploration_artifacts import write_exploration_run

DEFAULT_DEPTH = 4
DEFAULT_BUDGET_SECONDS = 180.0


class ExplorationNotReadyError(ValueError):
    """Setup is missing something exploration needs. ``reason`` names it exactly."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"exploration is not ready: {reason}")
        self.reason = reason


@dataclass(frozen=True)
class ExplorationUseCaseResult:
    artifact: ExplorationRun
    path: Path


@dataclass(frozen=True)
class _Pair:
    webhook: NormalControlInstance
    callback: NormalControlInstance | None


def _pairs(applicability: ScenarioApplicabilityArtifact) -> tuple[_Pair, ...]:
    """Every webhook that reaches the value target, with its browser callback if any."""

    controls = {item.control_id: item for item in applicability.normal_controls}
    callbacks: dict[str, NormalControlInstance] = {}
    webhooks: list[NormalControlInstance] = []
    for scenario in applicability.scenarios:
        for instance in scenario.instances:
            if (
                instance.state != ApplicabilityState.APPLICABLE
                or instance.normal_control_id is None
            ):
                continue
            if scenario.scenario_id == ScenarioId.SG_01:
                webhooks.append(controls[instance.normal_control_id])
            elif scenario.scenario_id == ScenarioId.SG_09 and instance.companion_control_id:
                callbacks.setdefault(
                    instance.normal_control_id, controls[instance.companion_control_id]
                )
    unique = {item.control_id: item for item in webhooks}
    return tuple(_Pair(unique[key], callbacks.get(key)) for key in sorted(unique))


def _callback_exclusion(
    applicability: ScenarioApplicabilityArtifact, webhook: NormalControlInstance
) -> ExclusionReason:
    """Tell a merchant without a usable callback from one that could not be read."""

    unresolved = any(
        instance.state == ApplicabilityState.INDETERMINATE
        and instance.normal_control_id in {None, webhook.control_id}
        for scenario in applicability.scenarios
        if scenario.scenario_id == ScenarioId.SG_09
        for instance in scenario.instances
    )
    if unresolved:
        return ExclusionReason.CHECKOUT_CALLBACK_UNRESOLVED
    return ExclusionReason.NO_CHECKOUT_CALLBACK


def _allowed_steps(
    applicability: ScenarioApplicabilityArtifact, pair: _Pair
) -> tuple[frozenset[SequenceStep], tuple[ExcludedStep, ...]]:
    allowed = {SequenceStep.CAPTURED, SequenceStep.DUPLICATE, SequenceStep.AUTHORIZED}
    excluded: list[ExcludedStep] = []
    if pair.callback is not None:
        allowed.add(SequenceStep.CALLBACK)
    else:
        excluded.append(
            ExcludedStep(
                step=SequenceStep.CALLBACK, reason=_callback_exclusion(applicability, pair.webhook)
            )
        )
    recovery = applicability.policy.crash_recovery
    recovery_policy = recovery.confirmed_policy if recovery and recovery.evidence_current else None
    if recovery_policy == CrashRecoveryPolicy.WEBHOOK_REDELIVERY:
        allowed |= {SequenceStep.CRASH_AT_VALUE, SequenceStep.REDELIVER}
    else:
        reason = (
            ExclusionReason.CRASH_RECOVERY_UNDECLARED
            if recovery_policy is None
            else ExclusionReason.CRASH_RECOVERY_IS_SEPARATE
        )
        excluded.append(ExcludedStep(step=SequenceStep.CRASH_AT_VALUE, reason=reason))
    deployment = applicability.policy.worker_deployment
    deployment_policy = (
        deployment.confirmed_policy if deployment and deployment.evidence_current else None
    )
    if deployment_policy == WorkerDeploymentPolicy.MULTIPLE_WORKERS:
        allowed.add(SequenceStep.INFLIGHT_DUPLICATE)
    else:
        reason = (
            ExclusionReason.WORKER_DEPLOYMENT_UNDECLARED
            if deployment_policy is None
            else ExclusionReason.SINGLE_WORKER_DEPLOYMENT
        )
        excluded.append(ExcludedStep(step=SequenceStep.INFLIGHT_DUPLICATE, reason=reason))
    return frozenset(allowed), tuple(excluded)


def _path(analyzed: ApplicabilityUseCaseResult, control: NormalControlInstance) -> str:
    details = next(
        item.details
        for item in analyzed.snapshot.graph.nodes
        if item.node_id == control.ingress_node_id
    )
    assert isinstance(details, PaymentIngressDetails)
    return details.registration.effective_path or "UNKNOWN"


_WORKERS = (ReplayWorker.A, ReplayWorker.B)


def _replay(trial: SequenceTrial) -> tuple[tuple[ReplayRequest, ...], tuple[ReplayEvent, ...]]:
    observations = {item.request_id: item.observations for item in trial.observations}
    arrivals: dict[str, int] = {}
    for evidence in trial.workers:
        for event in evidence.transcript.events:
            arrivals.setdefault(event.request_id, event.observed_at_ns or 0)
    sent = sorted(
        (
            (request, worker)
            for worker, evidence in zip(_WORKERS, trial.workers, strict=False)
            for request in evidence.requests
        ),
        key=lambda item: arrivals.get(item[0].request_id, 0),
    )
    ordinals: dict[str, int] = {}
    requests: list[ReplayRequest] = []
    for ordinal, (request, worker) in enumerate(sent):
        ordinals[request.request_id] = ordinal
        summary = observations.get(request.request_id)
        requests.append(
            ReplayRequest(
                ordinal=ordinal,
                role=request.role,
                worker=worker,
                status_code=request.status_code,
                returned_count=summary.returned_normally_count if summary else 0,
            )
        )
    recorded = [
        (event, worker)
        for worker, evidence in zip(_WORKERS, trial.workers, strict=False)
        for event in evidence.transcript.events
        if event.request_id in ordinals and event.observed_at_ns is not None
    ]
    if not recorded:
        return tuple(requests), ()
    start = min(event.observed_at_ns or 0 for event, _ in recorded)
    recorded.sort(key=lambda item: (item[0].observed_at_ns or 0, item[1].value, item[0].sequence))
    return tuple(requests), tuple(
        ReplayEvent(
            at_us=((event.observed_at_ns or 0) - start) // 1000,
            request_ordinal=ordinals[event.request_id],
            worker=worker,
            kind=event.kind,
            graph_node_id=(
                event.customer_value_node_id
                or event.mutation_node_id
                or event.acknowledgement_node_id
                or event.ingress_node_id
            ),
            status_code=event.status_code,
        )
        for event, worker in recorded
    )


def _trial_state(result: VerificationResultState, reason: ScenarioResultReasonCode) -> TrialState:
    if result == VerificationResultState.VERIFIED_PASS:
        return TrialState.PASSED
    if result == VerificationResultState.VERIFIED_FAIL:
        return TrialState.FAILED
    if reason == ScenarioResultReasonCode.VALUE_FAULT_NOT_REACHED:
        return TrialState.NOT_REALIZED
    return TrialState.UNVERIFIED


def _sources(
    analyzed: ApplicabilityUseCaseResult, trials: tuple[SequenceTrialRecord, ...]
) -> tuple[ReplaySource, ...]:
    used = {event.graph_node_id for trial in trials for event in trial.timeline}
    index = analyzed.snapshot.source_index
    symbols = {item.symbol_id: item for item in index.symbols}
    files = {item.path: item.content_fingerprint for item in index.indexed_files}
    result: list[ReplaySource] = []
    for node in sorted(analyzed.snapshot.graph.nodes, key=lambda item: item.node_id):
        if node.node_id not in used:
            continue
        symbol = symbols.get(node.backing_symbol_id) if node.backing_symbol_id else None
        location = (
            symbol.source_location
            if symbol is not None
            else next(
                (item.source_location for item in node.provenance if item.source_location), None
            )
        )
        if location is not None and location.path in files:
            result.append(
                ReplaySource(
                    graph_node_id=node.node_id,
                    label=node.label,
                    location=location,
                    file_fingerprint=files[location.path],
                )
            )
    return tuple(result)


def explore_merchant(
    repository_root: Path,
    config_path: Path,
    *,
    max_depth: int = DEFAULT_DEPTH,
    budget_seconds: float = DEFAULT_BUDGET_SECONDS,
    keep_going: bool = False,
    webhook_path: str | None = None,
    on_progress: ProgressSink = ignore_progress,
    cancelled: CancelCheck = never_cancelled,
) -> ExplorationUseCaseResult:
    """Search for the shortest payment history that delivers value twice or never."""

    if not 1 <= max_depth <= MAX_DEPTH or budget_seconds <= 0:
        raise ValueError(f"depth must be 1 to {MAX_DEPTH} and the budget must be positive")
    created = datetime.now(UTC)
    config = load_config(config_path)
    rules = razorpay_rule_catalog_fingerprint()
    analyzed = analyze_applicability(repository_root, config_path, generated_at=created)
    applicability = analyzed.artifact
    pairs = _pairs(applicability)
    if not pairs:
        raise ExplorationNotReadyError("NO_APPLICABLE_WEBHOOK")
    paths = [_path(analyzed, item.webhook) for item in pairs]
    if webhook_path is not None and webhook_path not in paths:
        raise ExplorationNotReadyError("WEBHOOK_PATH_NOT_FOUND")
    chosen = paths.index(webhook_path) if webhook_path is not None else 0
    pair = pairs[chosen]
    context = build_sequence_context(
        repository_root,
        config_path,
        analyzed=analyzed,
        webhook_control_id=pair.webhook.control_id,
        callback_control_id=pair.callback.control_id if pair.callback is not None else None,
    )
    if not isinstance(context, SequenceContext):
        raise ExplorationNotReadyError(context.value)
    allowed, excluded = _allowed_steps(applicability, pair)
    planned = plan_sequences(allowed, max_depth)
    deadline = time.monotonic() + budget_seconds
    on_progress(ProgressEventV1(kind=ProgressKind.STARTED, completed=0, total=len(planned)))

    def run_trial(
        ordinal: int, steps: tuple[SequenceStep, ...], delivery_proven: bool
    ) -> SequenceTrialRecord:
        on_progress(
            ProgressEventV1(
                kind=ProgressKind.SEQUENCE_STARTED,
                completed=ordinal - 1,
                total=len(planned),
                steps=steps,
            )
        )
        execution_id = new_scenario_execution_id()
        started = time.monotonic()
        trial = run_sequence(
            context, steps, execution_id=execution_id, delivery_proven=delivery_proven
        )
        judgement = trial.judgement
        if judgement is not None:
            result, reason = judgement.result, judgement.reason
        else:
            assert trial.failure is not None
            result, reason = VerificationResultState.UNVERIFIED, trial.failure
        requests, timeline = _replay(trial)
        record = SequenceTrialRecord(
            ordinal=ordinal,
            execution_id=execution_id,
            steps=steps,
            state=_trial_state(result, reason),
            result=result,
            reason=reason,
            outcome=judgement.outcome if judgement is not None else None,
            duration_ms=int((time.monotonic() - started) * 1000),
            transcript_fingerprints=tuple(
                item.transcript.transcript_fingerprint for item in trial.workers
            ),
            diagnostics=trial.diagnostics,
            requests=requests,
            timeline=timeline,
        )
        on_progress(
            ProgressEventV1(
                kind=ProgressKind.SEQUENCE_FINISHED,
                completed=ordinal,
                total=len(planned),
                steps=steps,
                result=result,
                reason=reason,
                delivered_count=record.outcome.delivered_count if record.outcome else None,
            )
        )
        return record

    trials, stop_reason = search(
        planned,
        run_trial,
        keep_going=keep_going,
        budget_left=lambda: time.monotonic() < deadline,
        cancelled=cancelled,
    )
    completed = datetime.now(UTC)
    validate_unchanged_authority(
        config,
        analyzed,
        load_config(config_path),
        analyze_applicability(repository_root, config_path, generated_at=completed),
        rules,
    )
    on_progress(
        ProgressEventV1(kind=ProgressKind.PUBLISHING, completed=len(trials), total=len(planned))
    )
    snapshot = analyzed.snapshot
    value = next(
        item
        for item in snapshot.source_index.symbols
        if item.symbol_id == pair.webhook.customer_value_symbol_id
    )
    probe = config.semantics.effect_probe if config.semantics is not None else None
    fields: dict[str, object] = {
        "producer_version": __version__,
        "generated_at": completed,
        "run_id": new_exploration_run_id(),
        "project_id": config.project.id,
        "created_at": created,
        "completed_at": completed,
        "authority": ExplorationAuthority(
            project_source_fingerprint=snapshot.source_index.project_source_fingerprint,
            graph_fingerprint=snapshot.graph.graph_fingerprint,
            applicability_fingerprint=applicability.applicability_fingerprint,
            effect_probe_symbol_id=probe.symbol_id if probe is not None else None,
        ),
        "target": ExplorationTarget(
            webhook_control_id=pair.webhook.control_id,
            webhook_path=paths[chosen],
            callback_control_id=pair.callback.control_id if pair.callback is not None else None,
            callback_path=_path(analyzed, pair.callback) if pair.callback is not None else None,
            customer_value_symbol_id=value.symbol_id,
            customer_value_name=value.qualified_name,
        ),
        "unexplored_webhook_paths": tuple(
            path for index, path in enumerate(paths) if index != chosen
        ),
        "max_depth": max_depth,
        "budget_seconds": budget_seconds,
        "keep_going": keep_going,
        "allowed_steps": tuple(step for step in SequenceStep if step in allowed),
        "excluded_steps": excluded,
        "planned_count": len(planned),
        "trials": trials,
        "outcome": derive_outcome(trials, len(planned)),
        "stop_reason": stop_reason,
        "counterexamples": derive_counterexamples(trials),
        "sources": _sources(analyzed, trials),
    }
    draft = ExplorationRun.model_construct(**fields)  # type: ignore[arg-type]
    fingerprint = fingerprint_json(draft.model_dump(mode="json", exclude={"run_fingerprint"}))
    artifact = ExplorationRun.model_validate({**fields, "run_fingerprint": fingerprint})
    return ExplorationUseCaseResult(artifact, write_exploration_run(repository_root, artifact))


@dataclass(frozen=True)
class SourceExcerpt:
    """Merchant source for one replay node, or ``lines=None`` if it changed since."""

    source: ReplaySource
    first_line: int
    lines: tuple[str, ...] | None


def exploration_source_excerpts(
    repository_root: Path, run: ExplorationRun, *, context_lines: int = 3, limit: int = 40
) -> tuple[SourceExcerpt, ...]:
    """Read the lines a replay points at, only while the file is the one explored."""

    root = repository_root.resolve(strict=True)
    result: list[SourceExcerpt] = []
    for source in run.sources:
        first = max(1, source.location.line_start - context_lines)
        lines: tuple[str, ...] | None = None
        candidate = root / source.location.path
        try:
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(root)
            raw = resolved.read_bytes()
            if not candidate.is_symlink() and sha256_digest(raw) == source.file_fingerprint:
                last = min(source.location.line_end + context_lines, first + limit - 1)
                lines = tuple(raw.decode("utf-8").splitlines()[first - 1 : last])
        except (OSError, ValueError):
            lines = None
        result.append(SourceExcerpt(source=source, first_line=first, lines=lines))
    return tuple(result)
