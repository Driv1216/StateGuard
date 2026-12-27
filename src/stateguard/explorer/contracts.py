"""Immutable evidence for one exploration of payment event sequences."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from stateguard.contracts.common import (
    ArtifactFields,
    ExplorationRunId,
    GraphNodeId,
    NormalControlId,
    PersistedArtifactModel,
    ProjectId,
    ScenarioExecutionId,
    Sha256Digest,
    SourceLocation,
    SymbolId,
)
from stateguard.contracts.identity import fingerprint_json
from stateguard.failure_lab.contracts import (
    ScenarioResultReasonCode,
    SequenceOutcomeEvidence,
    SequenceRequestRole,
    SequenceStep,
    VerificationResultState,
)
from stateguard.failure_lab.sequence import delivery_count
from stateguard.runtime.contracts import RuntimeCapabilityReasonCode, RuntimeObservationKind

MAX_DEPTH = 6


class ExclusionReason(StrEnum):
    """Why a kind of step was left out of the search."""

    NO_CHECKOUT_CALLBACK = "NO_CHECKOUT_CALLBACK"
    CHECKOUT_CALLBACK_UNRESOLVED = "CHECKOUT_CALLBACK_UNRESOLVED"
    CRASH_RECOVERY_UNDECLARED = "CRASH_RECOVERY_UNDECLARED"
    CRASH_RECOVERY_IS_SEPARATE = "CRASH_RECOVERY_IS_SEPARATE"
    WORKER_DEPLOYMENT_UNDECLARED = "WORKER_DEPLOYMENT_UNDECLARED"
    SINGLE_WORKER_DEPLOYMENT = "SINGLE_WORKER_DEPLOYMENT"


class StopReason(StrEnum):
    FIRST_FAILURE = "FIRST_FAILURE"
    ALL_SEQUENCES_TRIED = "ALL_SEQUENCES_TRIED"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    CANCELLED = "CANCELLED"
    BASELINE_UNPROVEN = "BASELINE_UNPROVEN"


class ExplorationOutcome(StrEnum):
    COUNTEREXAMPLE_FOUND = "COUNTEREXAMPLE_FOUND"
    NO_FAILURE_FOUND = "NO_FAILURE_FOUND"
    INCOMPLETE = "INCOMPLETE"


class ViolationKind(StrEnum):
    DUPLICATE_VALUE = "DUPLICATE_VALUE"
    LOST_VALUE = "LOST_VALUE"


class TrialState(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    UNVERIFIED = "UNVERIFIED"
    # The merchant answered without entering the value target, so the planned crash or
    # hold had nothing to act on. The same history without the fault is its own sequence.
    NOT_REALIZED = "NOT_REALIZED"


class ExcludedStep(PersistedArtifactModel):
    step: SequenceStep
    reason: ExclusionReason


class ReplayWorker(StrEnum):
    A = "A"
    B = "B"


class ReplayRequest(PersistedArtifactModel):
    ordinal: int = Field(ge=0)
    role: SequenceRequestRole
    worker: ReplayWorker
    status_code: int | None = Field(default=None, ge=100, le=599)
    returned_count: int = Field(ge=0)


class ReplayEvent(PersistedArtifactModel):
    """One recorded observation, placed on the clock both workers share."""

    at_us: int = Field(ge=0)
    request_ordinal: int = Field(ge=0)
    worker: ReplayWorker
    kind: RuntimeObservationKind
    graph_node_id: GraphNodeId
    status_code: int | None = Field(default=None, ge=100, le=599)


class SequenceTrialRecord(PersistedArtifactModel):
    ordinal: int = Field(ge=1)
    execution_id: ScenarioExecutionId
    steps: tuple[SequenceStep, ...] = Field(min_length=1, max_length=MAX_DEPTH)
    state: TrialState
    result: VerificationResultState
    reason: ScenarioResultReasonCode
    outcome: SequenceOutcomeEvidence | None = None
    duration_ms: int = Field(ge=0)
    transcript_fingerprints: tuple[Sha256Digest, ...] = ()
    diagnostics: tuple[RuntimeCapabilityReasonCode, ...] = ()
    requests: tuple[ReplayRequest, ...] = ()
    timeline: tuple[ReplayEvent, ...] = ()

    @model_validator(mode="after")
    def validate_trial(self) -> SequenceTrialRecord:
        expected = {
            TrialState.PASSED: VerificationResultState.VERIFIED_PASS,
            TrialState.FAILED: VerificationResultState.VERIFIED_FAIL,
        }.get(self.state, VerificationResultState.UNVERIFIED)
        if self.result != expected:
            raise ValueError("trial state must follow its deterministic result")
        if self.state in {TrialState.PASSED, TrialState.FAILED}:
            delivered = self.outcome.delivered_count if self.outcome is not None else None
            if delivered is None or (delivered == 1) != (self.state == TrialState.PASSED):
                raise ValueError("a proven trial must carry the matching delivered value")
            if not self.transcript_fingerprints or not self.timeline or not self.requests:
                raise ValueError("a proven trial requires its recorded evidence")
        if tuple(item.ordinal for item in self.requests) != tuple(range(len(self.requests))):
            raise ValueError("replay requests must be numbered in order")
        if any(item.request_ordinal >= len(self.requests) for item in self.timeline):
            raise ValueError("a replay event must belong to a recorded request")
        if [item.at_us for item in self.timeline] != sorted(item.at_us for item in self.timeline):
            raise ValueError("replay events must be in time order")
        return self


class Counterexample(PersistedArtifactModel):
    trial_ordinal: int = Field(ge=1)
    violation: ViolationKind
    steps: tuple[SequenceStep, ...] = Field(min_length=1)
    delivered_count: int = Field(ge=0)
    # False when a shorter sequence could not be proven either way.
    shortest_proven: bool


class ExplorationTarget(PersistedArtifactModel):
    webhook_control_id: NormalControlId
    webhook_path: str = Field(min_length=1, max_length=4096)
    callback_control_id: NormalControlId | None = None
    callback_path: str | None = Field(default=None, min_length=1, max_length=4096)
    customer_value_symbol_id: SymbolId
    customer_value_name: str = Field(min_length=1, max_length=512)


class ReplaySource(PersistedArtifactModel):
    """Where one graph node lives in the merchant source that was explored."""

    graph_node_id: GraphNodeId
    label: str = Field(min_length=1, max_length=4096)
    location: SourceLocation
    file_fingerprint: Sha256Digest


class ExplorationAuthority(PersistedArtifactModel):
    project_source_fingerprint: Sha256Digest
    graph_fingerprint: Sha256Digest
    applicability_fingerprint: Sha256Digest
    effect_probe_symbol_id: SymbolId | None = None


class ExplorationRun(ArtifactFields):
    artifact_type: Literal["EXPLORATION_RUN"] = "EXPLORATION_RUN"
    schema_version: Literal[1] = 1
    run_id: ExplorationRunId
    project_id: ProjectId
    created_at: datetime
    completed_at: datetime
    authority: ExplorationAuthority
    target: ExplorationTarget
    unexplored_webhook_paths: tuple[str, ...] = ()
    # Depth counts deliveries, so a step that sends two requests uses two.
    max_depth: int = Field(ge=1, le=MAX_DEPTH)
    budget_seconds: float = Field(gt=0)
    keep_going: bool
    allowed_steps: tuple[SequenceStep, ...] = Field(min_length=1)
    excluded_steps: tuple[ExcludedStep, ...] = ()
    planned_count: int = Field(ge=1)
    trials: tuple[SequenceTrialRecord, ...]
    outcome: ExplorationOutcome
    stop_reason: StopReason
    counterexamples: tuple[Counterexample, ...] = ()
    sources: tuple[ReplaySource, ...] = ()
    run_fingerprint: Sha256Digest

    @model_validator(mode="after")
    def validate_run(self) -> ExplorationRun:
        if tuple(item.ordinal for item in self.trials) != tuple(range(1, len(self.trials) + 1)):
            raise ValueError("trials must be numbered in the order they ran")
        if len(self.trials) > self.planned_count:
            raise ValueError("an exploration cannot run more sequences than it planned")
        lengths = [delivery_count(item.steps) for item in self.trials]
        if lengths != sorted(lengths) or len({item.steps for item in self.trials}) != len(lengths):
            raise ValueError("sequences must be distinct and tried shortest first")
        if any(step not in self.allowed_steps for item in self.trials for step in item.steps):
            raise ValueError("a trial used a step outside the search")
        if self.outcome != derive_outcome(self.trials, self.planned_count):
            raise ValueError("exploration outcome must follow from its trials")
        if self.counterexamples != derive_counterexamples(self.trials):
            raise ValueError("counterexamples must follow from failed trials")
        payload = self.model_dump(mode="json", exclude={"run_fingerprint"})
        if self.run_fingerprint != fingerprint_json(payload):
            raise ValueError("exploration run fingerprint does not match its content")
        return self


def derive_outcome(
    trials: tuple[SequenceTrialRecord, ...], planned_count: int
) -> ExplorationOutcome:
    """A clean result needs every planned sequence tried and none left unproven."""

    if any(item.state == TrialState.FAILED for item in trials):
        return ExplorationOutcome.COUNTEREXAMPLE_FOUND
    if len(trials) == planned_count and not any(
        item.state == TrialState.UNVERIFIED for item in trials
    ):
        return ExplorationOutcome.NO_FAILURE_FOUND
    return ExplorationOutcome.INCOMPLETE


def violation_of(trial: SequenceTrialRecord) -> ViolationKind:
    if trial.reason == ScenarioResultReasonCode.SEQUENCE_NEVER_DELIVERED_VALUE:
        return ViolationKind.LOST_VALUE
    return ViolationKind.DUPLICATE_VALUE


def derive_counterexamples(
    trials: tuple[SequenceTrialRecord, ...],
) -> tuple[Counterexample, ...]:
    """Keep the first, and therefore shortest, failure of each kind."""

    found: dict[ViolationKind, Counterexample] = {}
    for trial in trials:
        if trial.state != TrialState.FAILED or violation_of(trial) in found:
            continue
        assert trial.outcome is not None and trial.outcome.delivered_count is not None
        found[violation_of(trial)] = Counterexample(
            trial_ordinal=trial.ordinal,
            violation=violation_of(trial),
            steps=trial.steps,
            delivered_count=trial.outcome.delivered_count,
            shortest_proven=not any(
                item.state == TrialState.UNVERIFIED
                and delivery_count(item.steps) < delivery_count(trial.steps)
                for item in trials
            ),
        )
    return tuple(found.values())
