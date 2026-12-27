"""SQLite storage for jobs and their event logs.

Verification and exploration results stay in their immutable JSON artifacts. This
database only remembers what was running and what it reported, so losing it loses no
evidence.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from pydantic import TypeAdapter

from stateguard.control.contracts import ControlErrorV1

from .contracts import JobEventV1, JobRequest, JobState, JobV1

_SCHEMA_VERSION = 1
_KEPT_JOBS = 50
_REQUEST: TypeAdapter[JobRequest] = TypeAdapter(JobRequest)
_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    request TEXT NOT NULL,
    state TEXT NOT NULL,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    run_id TEXT,
    error TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_running_job ON jobs(state) WHERE state = 'RUNNING';
CREATE TABLE IF NOT EXISTS job_events (
    job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    sequence INTEGER NOT NULL,
    event TEXT NOT NULL,
    PRIMARY KEY (job_id, sequence)
) WITHOUT ROWID;
"""


class JobStoreError(Exception):
    """The job database is missing permissions, damaged or from a newer version."""


class JobAlreadyRunningError(Exception):
    """This project already has a running job."""


class JobNotFoundError(Exception):
    """No job has this ID."""


class JobStore:
    def __init__(self, project_root: Path) -> None:
        self.directory = project_root / ".stateguard"
        self.path = self.directory / "jobs.sqlite3"
        self.lock_path = self.directory / "jobs.lock"

    @property
    def exists(self) -> bool:
        return self.path.is_file()

    def prepare(self) -> None:
        """Create the database. Reading a project never does this."""

        if self.directory.is_symlink() or self.path.is_symlink():
            raise JobStoreError("refusing to use symlinked job storage")
        try:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.close(os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600))
            with self._connect() as connection:
                connection.execute("PRAGMA journal_mode = WAL")
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                if version not in {0, _SCHEMA_VERSION}:
                    raise JobStoreError("job storage was written by another StateGuard version")
                connection.executescript(_SCHEMA)
                connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
        except OSError as exc:
            raise JobStoreError("job storage is unavailable") from exc

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """A short connection per call, so any thread or process may use the store."""

        connection: sqlite3.Connection | None = None
        try:
            connection = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection
        except sqlite3.IntegrityError:
            raise
        except sqlite3.Error as exc:
            raise JobStoreError("job storage is unavailable") from exc
        finally:
            if connection is not None:
                connection.close()

    def create(self, job_id: str, request: JobRequest) -> JobV1:
        with self._connect() as connection:
            try:
                connection.execute(
                    "INSERT INTO jobs(job_id, request, state, created_at) VALUES (?, ?, ?, ?)",
                    (job_id, request.model_dump_json(), JobState.RUNNING, _now()),
                )
            except sqlite3.IntegrityError as exc:
                raise JobAlreadyRunningError from exc
            connection.execute(
                "DELETE FROM jobs WHERE state != 'RUNNING' AND job_id NOT IN "
                "(SELECT job_id FROM jobs ORDER BY created_at DESC LIMIT ?)",
                (_KEPT_JOBS,),
            )
        return self.get(job_id)

    def _job(self, connection: sqlite3.Connection, row: sqlite3.Row) -> JobV1:
        last = connection.execute(
            "SELECT COALESCE(MAX(sequence), 0) FROM job_events WHERE job_id = ?", (row["job_id"],)
        ).fetchone()[0]
        return JobV1(
            job_id=row["job_id"],
            request=_REQUEST.validate_json(row["request"]),
            state=JobState(row["state"]),
            created_at=row["created_at"],
            finished_at=row["finished_at"],
            cancel_requested=bool(row["cancel_requested"]),
            run_id=row["run_id"],
            error=ControlErrorV1.model_validate_json(row["error"]) if row["error"] else None,
            last_event_sequence=last,
        )

    def get(self, job_id: str) -> JobV1:
        if not self.exists:
            raise JobNotFoundError
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                raise JobNotFoundError
            return self._job(connection, row)

    def recent(self, limit: int = 20) -> tuple[JobV1, ...]:
        if not self.exists:
            return ()
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC, job_id LIMIT ?", (limit,)
            ).fetchall()
            return tuple(self._job(connection, row) for row in rows)

    def running(self) -> JobV1 | None:
        return next((item for item in self.recent() if item.state == JobState.RUNNING), None)

    def request_cancel(self, job_id: str) -> JobV1:
        with self._connect() as connection:
            connection.execute(
                "UPDATE jobs SET cancel_requested = 1 WHERE job_id = ? AND state = 'RUNNING'",
                (job_id,),
            )
        return self.get(job_id)

    def append(self, event: JobEventV1) -> None:
        with self._connect() as connection:
            self._insert_event(connection, event)

    @staticmethod
    def _insert_event(connection: sqlite3.Connection, event: JobEventV1) -> None:
        connection.execute(
            "INSERT INTO job_events(job_id, sequence, event) VALUES (?, ?, ?)",
            (event.job_id, event.sequence, event.model_dump_json()),
        )

    def finish(
        self,
        job_id: str,
        state: JobState,
        *,
        run_id: str | None = None,
        error: ControlErrorV1 | None = None,
    ) -> None:
        """Record the final state and its event together, exactly once."""

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            updated = connection.execute(
                "UPDATE jobs SET state = ?, finished_at = ?, run_id = ?, error = ? "
                "WHERE job_id = ? AND state = 'RUNNING'",
                (state, _now(), run_id, error.model_dump_json() if error else None, job_id),
            )
            if updated.rowcount == 1:
                last = connection.execute(
                    "SELECT COALESCE(MAX(sequence), 0) FROM job_events WHERE job_id = ?", (job_id,)
                ).fetchone()[0]
                self._insert_event(
                    connection,
                    JobEventV1(
                        job_id=job_id,
                        sequence=last + 1,
                        at=datetime.now(UTC),
                        state=state,
                        run_id=run_id,
                        error=error,
                    ),
                )
            connection.execute("COMMIT")

    def events_after(self, job_id: str, sequence: int) -> tuple[JobEventV1, ...]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT event FROM job_events WHERE job_id = ? AND sequence > ? ORDER BY sequence",
                (job_id, sequence),
            ).fetchall()
        return tuple(JobEventV1.model_validate_json(row["event"]) for row in rows)

    def interrupt_orphans(self) -> None:
        """Close jobs whose server is gone. Call only while holding the runner lock."""

        for job in self.recent():
            if job.state == JobState.RUNNING:
                self.finish(job.job_id, JobState.INTERRUPTED)


def _now() -> str:
    return datetime.now(UTC).isoformat()


class RunnerLock:
    """An OS lock that marks the one process running this project's job.

    The system drops it when a process dies, so a leftover RUNNING job with a free
    lock is certainly orphaned. A stored process ID could not prove that.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._handle: IO[bytes] | None = None

    def acquire(self) -> bool:
        if self._handle is not None:
            return False
        handle = open(self.path, "ab")  # noqa: SIM115 - held open while the lock is held
        try:
            if os.name == "posix":
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
        except OSError:
            handle.close()
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None
