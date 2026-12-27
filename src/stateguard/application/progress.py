"""Typed progress that long operations report, and how a caller asks them to stop."""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from typing import Literal

from pydantic import Field

from stateguard.applicability.contracts import ScenarioId
from stateguard.contracts.common import PersistedArtifactModel
from stateguard.failure_lab.contracts import (
    ScenarioResultReasonCode,
    SequenceStep,
    VerificationResultState,
)


class ProgressKind(StrEnum):
    STARTED = "STARTED"
    SCENARIO_STARTED = "SCENARIO_STARTED"
    CHECK_FINISHED = "CHECK_FINISHED"
    SEQUENCE_STARTED = "SEQUENCE_STARTED"
    SEQUENCE_FINISHED = "SEQUENCE_FINISHED"
    PUBLISHING = "PUBLISHING"


class ProgressEventV1(PersistedArtifactModel):
    """One step of a running operation. ``completed`` of ``total`` units are done."""

    schema_version: Literal[1] = 1
    kind: ProgressKind
    completed: int = Field(ge=0)
    total: int = Field(ge=0)
    scenario_id: ScenarioId | None = None
    assertion_key: str | None = None
    steps: tuple[SequenceStep, ...] = ()
    result: VerificationResultState | None = None
    reason: ScenarioResultReasonCode | None = None
    delivered_count: int | None = None


ProgressSink = Callable[[ProgressEventV1], None]
CancelCheck = Callable[[], bool]


class OperationCancelledError(Exception):
    """The caller asked a running operation to stop before it published a result."""


def ignore_progress(event: ProgressEventV1) -> None:
    del event


def never_cancelled() -> bool:
    return False
