"""Requests, state and events for background operations."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from stateguard.application.progress import ProgressEventV1
from stateguard.control.contracts import ControlErrorV1, ControlModel
from stateguard.explorer.contracts import MAX_DEPTH

JobId = Annotated[str, StringConstraints(pattern=r"^sgjob_[0-9a-f]{32}$")]
MAX_BUDGET_SECONDS = 3600.0


class JobState(StrEnum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    # The server stopped or died before the operation finished.
    INTERRUPTED = "INTERRUPTED"


class VerifyJobRequest(ControlModel):
    kind: Literal["VERIFY"] = "VERIFY"


class ExploreJobRequest(ControlModel):
    kind: Literal["EXPLORE"] = "EXPLORE"
    max_depth: int = Field(default=4, ge=1, le=MAX_DEPTH)
    budget_seconds: float = Field(default=180.0, gt=0, le=MAX_BUDGET_SECONDS)
    keep_going: bool = False
    webhook_path: str | None = Field(default=None, min_length=1, max_length=4096)


JobRequest = Annotated[VerifyJobRequest | ExploreJobRequest, Field(discriminator="kind")]


class JobV1(ControlModel):
    schema_version: Literal[1] = 1
    job_id: JobId
    request: JobRequest
    state: JobState
    created_at: datetime
    finished_at: datetime | None = None
    cancel_requested: bool = False
    # The verification or exploration run this job published, if it published one.
    run_id: str | None = None
    error: ControlErrorV1 | None = None
    last_event_sequence: int = Field(ge=0)


class JobListV1(ControlModel):
    schema_version: Literal[1] = 1
    jobs: tuple[JobV1, ...] = ()


class JobEventV1(ControlModel):
    """One entry in a job's ordered log: either progress or its final state."""

    schema_version: Literal[1] = 1
    job_id: JobId
    sequence: int = Field(ge=1)
    at: datetime
    state: JobState
    progress: ProgressEventV1 | None = None
    run_id: str | None = None
    error: ControlErrorV1 | None = None
