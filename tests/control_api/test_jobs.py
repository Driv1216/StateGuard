"""Background jobs over HTTP: streaming, resuming, cancelling and recovering."""

from __future__ import annotations

import http.client
import json
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from ticketing_support import ticketing_merchant

from stateguard.application.control import ControlOperationError, StateGuardControl
from stateguard.application.progress import (
    OperationCancelledError,
    ProgressEventV1,
    ProgressKind,
)
from stateguard.control.contracts import ControlErrorCode
from stateguard.control_api.server import ControlHTTPServer
from stateguard.jobs.contracts import JobState, VerifyJobRequest
from stateguard.jobs.service import JobService
from stateguard.jobs.store import JobStore, RunnerLock

from .conftest import make_repository

ServerFactory = Callable[..., ControlHTTPServer]
RUN_ID = f"sgvrun_{'a' * 32}"


class FakeVerification:
    """Stands in for ``control.verify`` and moves only when the test says so."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.advance = threading.Semaphore(0)
        self.steps = 3

    def __call__(self, *, on_progress: Any, cancelled: Any) -> SimpleNamespace:
        for index in range(self.steps):
            on_progress(
                ProgressEventV1(
                    kind=ProgressKind.CHECK_FINISHED, completed=index + 1, total=self.steps
                )
            )
            self.started.set()
            while not self.advance.acquire(timeout=0.01):
                if cancelled():
                    raise ControlOperationError(ControlErrorCode.OPERATION_CANCELLED)
        return SimpleNamespace(run_id=RUN_ID)

    def finish(self) -> None:
        self.advance.release(self.steps)


@pytest.fixture
def slow_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, server_factory: ServerFactory
) -> tuple[ControlHTTPServer, FakeVerification]:
    repository, _ = make_repository(tmp_path)
    control = StateGuardControl(repository)
    fake = FakeVerification()
    monkeypatch.setattr(control, "verify", fake)
    return server_factory(control), fake


def _call(
    server: ControlHTTPServer, method: str, path: str, payload: object | None = None
) -> tuple[int, dict[str, Any]]:
    connection = http.client.HTTPConnection("127.0.0.1", server.listener_port, timeout=30)
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    connection.request(method, path, body=body, headers=headers)
    response = connection.getresponse()
    result = response.status, json.loads(response.read() or b"{}")
    connection.close()
    return result


@contextmanager
def _stream(
    server: ControlHTTPServer, job_id: str, last_event_id: str | None = None
) -> Iterator[http.client.HTTPResponse]:
    connection = http.client.HTTPConnection("127.0.0.1", server.listener_port, timeout=30)
    headers = {"Last-Event-ID": last_event_id} if last_event_id is not None else {}
    connection.request("GET", f"/api/v1/jobs/{job_id}/events", headers=headers)
    response = connection.getresponse()
    try:
        yield response
    finally:
        response.close()
        connection.close()


def _events(response: http.client.HTTPResponse, limit: int | None = None) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    while limit is None or len(events) < limit:
        line = response.readline()
        if not line:
            break
        if line.startswith(b"data: "):
            events.append(json.loads(line.removeprefix(b"data: ")))
    return events


def _start(server: ControlHTTPServer) -> str:
    status, job = _call(server, "POST", "/api/v1/jobs", {"kind": "VERIFY"})
    assert status == 202
    return str(job["job_id"])


def test_a_dropped_stream_resumes_without_gaps_or_repeats(
    slow_server: tuple[ControlHTTPServer, FakeVerification],
) -> None:
    server, fake = slow_server
    job_id = _start(server)
    fake.advance.release()
    with _stream(server, job_id) as response:
        assert response.status == 200
        assert response.getheader("Content-Type") == "text/event-stream; charset=utf-8"
        first = _events(response, limit=2)
    assert [item["sequence"] for item in first] == [1, 2]

    fake.finish()
    with _stream(server, job_id, "2") as response:
        rest = _events(response)
    assert [item["sequence"] for item in rest] == [3, 4]
    assert (rest[-1]["state"], rest[-1]["run_id"]) == ("SUCCEEDED", RUN_ID)

    with _stream(server, job_id, "4") as response:
        assert response.status == 204
    with _stream(server, job_id, "-1") as response:
        assert response.status == 400
    with _stream(server, job_id) as response:
        assert [item["sequence"] for item in _events(response)] == [1, 2, 3, 4]


def test_only_one_job_runs_and_configuration_waits_for_it(
    slow_server: tuple[ControlHTTPServer, FakeVerification],
) -> None:
    server, fake = slow_server
    job_id = _start(server)
    assert fake.started.wait(5)
    for method, path, payload in (
        ("POST", "/api/v1/jobs", {"kind": "EXPLORE"}),
        ("POST", "/api/v1/runs", {}),
        ("POST", "/api/v1/policy/confirm", {"fulfilment": "CAPTURE_REQUIRED"}),
        ("PUT", "/api/v1/config/runtime", {"mode": "static"}),
    ):
        status, error = _call(server, method, path, payload)
        assert (status, error["code"]) == (409, "JOB_ALREADY_RUNNING"), path
    # Reading must keep working while the job runs.
    assert _call(server, "GET", "/api/v1/project")[0] == 200
    assert _call(server, "GET", "/api/v1/jobs")[1]["jobs"][0]["job_id"] == job_id

    fake.finish()
    with _stream(server, job_id) as response:
        assert _events(response)[-1]["state"] == "SUCCEEDED"
    assert _call(server, "PUT", "/api/v1/config/runtime", {"mode": "static"})[0] == 200


def test_cancel_stops_the_job_and_is_safe_to_repeat(
    slow_server: tuple[ControlHTTPServer, FakeVerification],
) -> None:
    server, _ = slow_server
    job_id = _start(server)
    status, job = _call(server, "POST", f"/api/v1/jobs/{job_id}/cancel", {})
    assert (status, job["cancel_requested"]) == (202, True)
    with _stream(server, job_id) as response:
        last = _events(response)[-1]
    assert (last["state"], last["run_id"], last["error"]) == ("CANCELLED", None, None)
    assert _call(server, "POST", f"/api/v1/jobs/{job_id}/cancel", {})[1]["state"] == "CANCELLED"


def test_job_requests_are_validated(
    slow_server: tuple[ControlHTTPServer, FakeVerification],
) -> None:
    server, _ = slow_server
    for payload in ({}, {"kind": "SHELL"}, {"kind": "EXPLORE", "max_depth": 99}):
        assert _call(server, "POST", "/api/v1/jobs", payload)[0] == 422
    assert _call(server, "GET", "/api/v1/jobs/nope")[0] == 400
    missing = f"/api/v1/jobs/sgjob_{'0' * 32}"
    assert _call(server, "GET", missing)[0] == 404
    assert _call(server, "GET", f"{missing}/events")[0] == 404
    assert _call(server, "POST", missing, {})[0] == 405


def test_stopping_the_server_interrupts_its_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, _ = make_repository(tmp_path)
    control = StateGuardControl(repository)
    fake = FakeVerification()
    monkeypatch.setattr(control, "verify", fake)
    service = JobService(control)
    job = service.start(VerifyJobRequest())
    assert fake.started.wait(5)
    service.shutdown()
    assert service.get(job.job_id).state == JobState.INTERRUPTED


def test_a_killed_server_leaves_a_job_that_the_next_one_closes(tmp_path: Path) -> None:
    repository, _ = make_repository(tmp_path)
    script = f"""
import os, sys, threading
from pathlib import Path
from stateguard.jobs.contracts import VerifyJobRequest
from stateguard.jobs.store import JobStore, RunnerLock
store = JobStore(Path({str(repository)!r}))
store.prepare()
lock = RunnerLock(store.lock_path)
assert lock.acquire()
store.create("sgjob_" + "b" * 32, VerifyJobRequest())
print("ready", flush=True)
sys.stdin.read()
"""
    process = subprocess.Popen(
        [sys.executable, "-c", script],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env={"PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")},
    )
    assert process.stdout is not None
    assert process.stdout.readline().strip() == b"ready"
    job_id = "sgjob_" + "b" * 32
    service = JobService(StateGuardControl(repository))
    try:
        # While that process lives, its job is its own.
        service.recover()
        assert service.get(job_id).state == JobState.RUNNING
        with pytest.raises(ControlOperationError) as raised:
            service.start(VerifyJobRequest())
        assert raised.value.error.code == ControlErrorCode.JOB_ALREADY_RUNNING
    finally:
        process.kill()
        process.communicate()
    service.recover()
    assert service.get(job_id).state == JobState.INTERRUPTED


def test_reading_a_project_creates_no_job_storage(
    tmp_path: Path, server_factory: ServerFactory
) -> None:
    repository, _ = make_repository(tmp_path)
    server = server_factory(StateGuardControl(repository))
    assert _call(server, "GET", "/api/v1/jobs") == (200, {"schema_version": 1, "jobs": []})
    assert not (repository / ".stateguard").exists()


def test_a_damaged_job_store_does_not_stop_the_server(
    tmp_path: Path, server_factory: ServerFactory
) -> None:
    repository, _ = make_repository(tmp_path)
    (repository / ".stateguard").mkdir()
    (repository / ".stateguard" / "jobs.sqlite3").write_bytes(b"not a database" * 100)
    server = server_factory(StateGuardControl(repository))
    assert _call(server, "GET", "/api/v1/project")[0] == 200
    status, error = _call(server, "POST", "/api/v1/jobs", {"kind": "VERIFY"})
    assert (status, error["code"]) == (503, "JOB_STORE_UNAVAILABLE")


def test_runner_lock_is_exclusive(tmp_path: Path) -> None:
    first, second = RunnerLock(tmp_path / "lock"), RunnerLock(tmp_path / "lock")
    assert first.acquire()
    assert not second.acquire()
    first.release()
    assert second.acquire()
    second.release()


def test_old_jobs_are_pruned(tmp_path: Path) -> None:
    store = JobStore(tmp_path)
    store.prepare()
    for index in range(55):
        store.create(f"sgjob_{index:032x}", VerifyJobRequest())
        store.finish(f"sgjob_{index:032x}", JobState.SUCCEEDED)
    assert len(store.recent(limit=100)) == 50


def test_a_real_exploration_streams_and_serves_its_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, server_factory: ServerFactory
) -> None:
    repository, _ = ticketing_merchant(tmp_path, monkeypatch, "naive_fix")
    server = server_factory(StateGuardControl(repository))
    status, job = _call(server, "POST", "/api/v1/jobs", {"kind": "EXPLORE", "max_depth": 2})
    assert status == 202
    with _stream(server, job["job_id"]) as response:
        events = _events(response)
    assert events[-1]["state"] == "SUCCEEDED"
    finished = [
        item["progress"]
        for item in events
        if item["progress"] and item["progress"]["kind"] == "SEQUENCE_FINISHED"
    ]
    assert finished[-1]["result"] == "VERIFIED FAIL"

    run_id = events[-1]["run_id"]
    status, run = _call(server, "GET", f"/api/v1/explorations/{run_id}")
    assert (status, run["outcome"]) == (200, "COUNTEREXAMPLE_FOUND")
    status, listed = _call(server, "GET", "/api/v1/explorations")
    assert [item["run_id"] for item in listed["runs"]] == [run_id]
    status, sources = _call(server, "GET", f"/api/v1/explorations/{run_id}/sources")
    assert status == 200
    assert all(item["lines"] for item in sources["excerpts"])


def test_cancelled_exploration_keeps_what_it_proved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, server_factory: ServerFactory
) -> None:
    repository, _ = ticketing_merchant(tmp_path, monkeypatch, "hardened")
    server = server_factory(StateGuardControl(repository))
    _, job = _call(server, "POST", "/api/v1/jobs", {"kind": "EXPLORE", "max_depth": 4})
    with _stream(server, job["job_id"]) as response:
        _events(response, limit=4)
        _call(server, "POST", f"/api/v1/jobs/{job['job_id']}/cancel", {})
        last = _events(response)[-1]
    assert last["state"] == "CANCELLED"
    _, run = _call(server, "GET", f"/api/v1/explorations/{last['run_id']}")
    assert (run["outcome"], run["stop_reason"]) == ("INCOMPLETE", "CANCELLED")
    assert 1 <= len(run["trials"]) < run["planned_count"]


def test_cancelled_verification_publishes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, config = make_repository(tmp_path)
    from stateguard.application.verification import create_verification_run

    with pytest.raises(OperationCancelledError):
        create_verification_run(repository, config, cancelled=lambda: True)
    assert not (repository / ".stateguard" / "runs").exists()


def test_effect_probe_is_confirmed_over_http(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, server_factory: ServerFactory
) -> None:
    repository, _ = ticketing_merchant(tmp_path, monkeypatch, "hardened")
    server = server_factory(StateGuardControl(repository))
    path = "/api/v1/semantics/probe"
    status, project = _call(server, "POST", path, {"symbol": "app.domain.admission_passes_for"})
    assert status == 200
    assert project["configured_effect_probe_symbol_id"].startswith("sgsym_")
    assert _call(server, "POST", path, {"symbol": "app.domain.missing"})[0] == 422
    assert _call(server, "POST", path, {})[0] == 422
