"""Run one operation at a time in the background and record what it reports."""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from threading import Condition, Event, Thread

from stateguard.application.control import ControlOperationError, StateGuardControl
from stateguard.application.progress import ProgressEventV1
from stateguard.control.contracts import ControlErrorCode, control_error
from stateguard.explorer.contracts import StopReason

from .contracts import (
    ExploreJobRequest,
    JobEventV1,
    JobListV1,
    JobRequest,
    JobState,
    JobV1,
)
from .store import (
    JobAlreadyRunningError,
    JobNotFoundError,
    JobStore,
    JobStoreError,
    RunnerLock,
)

_JOB_ID = re.compile(r"sgjob_[0-9a-f]{32}")


class JobService:
    def __init__(self, control: StateGuardControl) -> None:
        self._control = control
        self._store = JobStore(control.project_root)
        self._lock = RunnerLock(self._store.lock_path)
        self._changed = Condition()
        self._cancel = Event()
        self._stopping = Event()
        self._thread: Thread | None = None

    def recover(self) -> None:
        """Mark jobs left running by a dead server. A live server keeps its own."""

        if not self._store.exists:
            return
        try:
            if self._lock.acquire():
                try:
                    self._store.interrupt_orphans()
                finally:
                    self._lock.release()
        except (JobStoreError, OSError):
            # History being unreadable must not stop the server from starting.
            return

    def start(self, request: JobRequest) -> JobV1:
        if self._stopping.is_set():
            raise ControlOperationError(ControlErrorCode.OPERATION_CANCELLED)
        try:
            self._store.prepare()
            if not self._lock.acquire():
                raise ControlOperationError(ControlErrorCode.JOB_ALREADY_RUNNING)
            try:
                # Holding the lock proves no other process is running a job.
                self._store.interrupt_orphans()
                job = self._store.create(f"sgjob_{uuid.uuid4().hex}", request)
                self._cancel.clear()
                self._thread = Thread(
                    target=self._run, args=(job,), name=f"stateguard-{job.job_id}"
                )
                self._thread.start()
            except BaseException:
                self._lock.release()
                raise
        except JobAlreadyRunningError as exc:
            raise ControlOperationError(ControlErrorCode.JOB_ALREADY_RUNNING) from exc
        except (JobStoreError, OSError) as exc:
            raise ControlOperationError(ControlErrorCode.JOB_STORE_UNAVAILABLE) from exc
        return job

    def _run(self, job: JobV1) -> None:
        sequence = 0

        def report(progress: ProgressEventV1) -> None:
            nonlocal sequence
            sequence += 1
            self._store.append(
                JobEventV1(
                    job_id=job.job_id,
                    sequence=sequence,
                    at=datetime.now(UTC),
                    state=JobState.RUNNING,
                    progress=progress,
                )
            )
            self._notify()

        def cancelled() -> bool:
            # Another server process may have recorded the request.
            return self._cancel.is_set() or self._store.get(job.job_id).cancel_requested

        run_id: str | None = None
        error = None
        try:
            run_id, stopped_early = self._operate(job.request, report, cancelled)
            state = JobState.CANCELLED if stopped_early else JobState.SUCCEEDED
        except ControlOperationError as exc:
            if exc.error.code == ControlErrorCode.OPERATION_CANCELLED:
                state = JobState.CANCELLED
            else:
                state, error = JobState.FAILED, exc.error
        except Exception:
            state, error = JobState.FAILED, control_error(ControlErrorCode.INTERNAL_ERROR)
        if self._stopping.is_set() and state == JobState.CANCELLED:
            state = JobState.INTERRUPTED
        try:
            self._store.finish(job.job_id, state, run_id=run_id, error=error)
        except JobStoreError:
            # Nothing else can be recorded. The next start marks this job interrupted.
            pass
        finally:
            self._lock.release()
            self._notify()

    def _operate(
        self,
        request: JobRequest,
        report: Callable[[ProgressEventV1], None],
        cancelled: Callable[[], bool],
    ) -> tuple[str, bool]:
        """Return the published run and whether cancelling cut it short.

        A cancelled exploration still publishes what it proved. A cancelled
        verification raises instead, because a partial run has no verdict.
        """

        if isinstance(request, ExploreJobRequest):
            run = self._control.explore(
                max_depth=request.max_depth,
                budget_seconds=request.budget_seconds,
                keep_going=request.keep_going,
                webhook_path=request.webhook_path,
                on_progress=report,
                cancelled=cancelled,
            )
            return run.run_id, run.stop_reason == StopReason.CANCELLED
        return self._control.verify(on_progress=report, cancelled=cancelled).run_id, False

    def _notify(self) -> None:
        with self._changed:
            self._changed.notify_all()

    def get(self, job_id: str) -> JobV1:
        if _JOB_ID.fullmatch(job_id) is None:
            raise ControlOperationError(ControlErrorCode.INVALID_JOB_ID)
        try:
            return self._store.get(job_id)
        except JobNotFoundError as exc:
            raise ControlOperationError(ControlErrorCode.JOB_NOT_FOUND) from exc
        except (JobStoreError, ValueError) as exc:
            raise ControlOperationError(ControlErrorCode.JOB_STORE_UNAVAILABLE) from exc

    def recent(self) -> JobListV1:
        try:
            return JobListV1(jobs=self._store.recent())
        except (JobStoreError, ValueError) as exc:
            raise ControlOperationError(ControlErrorCode.JOB_STORE_UNAVAILABLE) from exc

    def cancel(self, job_id: str) -> JobV1:
        """Ask a job to stop. It ends after the scenario or sequence it is on."""

        job = self.get(job_id)
        if job.state != JobState.RUNNING:
            return job
        try:
            job = self._store.request_cancel(job_id)
        except JobStoreError as exc:
            raise ControlOperationError(ControlErrorCode.JOB_STORE_UNAVAILABLE) from exc
        self._cancel.set()
        return job

    def require_idle(self) -> None:
        """Refuse work that would change what a running job is measuring."""

        try:
            running = self._store.running()
        except (JobStoreError, ValueError):
            return
        if running is not None:
            raise ControlOperationError(ControlErrorCode.JOB_ALREADY_RUNNING)

    def wait_for_events(
        self, job_id: str, after: int, timeout: float
    ) -> tuple[tuple[JobEventV1, ...], bool]:
        """Return newer events, waiting briefly for one, and whether the log is complete."""

        deadline = time.monotonic() + timeout
        while True:
            with self._changed:
                # The state is read first: once it is final, every event is already stored.
                finished = self.get(job_id).state != JobState.RUNNING
                events = self._store.events_after(job_id, after)
                remaining = deadline - time.monotonic()
                if events or finished or remaining <= 0 or self._stopping.is_set():
                    return events, finished
                # Another server may own the job, so do not rely on notifications alone.
                self._changed.wait(min(remaining, 0.5))

    def shutdown(self) -> None:
        self._stopping.set()
        self._cancel.set()
        self._notify()
        if self._thread is not None:
            self._thread.join()
