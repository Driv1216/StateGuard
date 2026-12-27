"""Exploration of the bundled merchant through real worker processes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from ticketing_support import SECRETS, replace_in, ticketing_merchant

from stateguard.application.exploration import (
    ExplorationNotReadyError,
    exploration_source_excerpts,
    explore_merchant,
)
from stateguard.application.progress import ProgressEventV1, ProgressKind
from stateguard.application.verification import VerificationAuthorityChangedError
from stateguard.cli.main import main
from stateguard.explorer.contracts import (
    ExclusionReason,
    ExplorationOutcome,
    ExplorationRun,
    ReplayWorker,
    StopReason,
    ViolationKind,
)
from stateguard.failure_lab.contracts import SequenceStep
from stateguard.runtime.contracts import RuntimeObservationKind
from stateguard.workspace.exploration_artifacts import (
    ExplorationRunArtifactError,
    InvalidExplorationRunIdError,
    list_exploration_runs,
    load_exploration_run,
)

S = SequenceStep


def _steps(run: ExplorationRun) -> dict[ViolationKind, tuple[SequenceStep, ...]]:
    return {item.violation: item.steps for item in run.counterexamples}


def test_naive_fix_yields_the_shortest_failure_of_each_kind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, config = ticketing_merchant(tmp_path, monkeypatch, "naive_fix")
    events: list[ProgressEventV1] = []
    result = explore_merchant(
        repository, config, max_depth=2, keep_going=True, on_progress=events.append
    )
    run = result.artifact
    assert run.outcome == ExplorationOutcome.COUNTEREXAMPLE_FOUND
    assert _steps(run) == {
        ViolationKind.DUPLICATE_VALUE: (S.CAPTURED, S.CALLBACK),
        ViolationKind.LOST_VALUE: (S.CRASH_AT_VALUE, S.REDELIVER),
    }
    assert all(item.shortest_proven for item in run.counterexamples)

    finished = [item for item in events if item.kind == ProgressKind.SEQUENCE_FINISHED]
    assert [item.steps for item in finished] == [item.steps for item in run.trials]
    assert {item.total for item in events} == {run.planned_count}

    crash = run.trials[run.counterexamples[1].trial_ordinal - 1]
    assert [item.worker for item in crash.requests] == [ReplayWorker.A, ReplayWorker.B]
    kinds = [item.kind for item in crash.timeline]
    assert RuntimeObservationKind.CUSTOMER_VALUE_PROCESS_TERMINATED in kinds
    # Every replayed event can be traced back to a place in the merchant's code.
    located = {item.graph_node_id for item in run.sources}
    assert {item.graph_node_id for trial in run.trials for item in trial.timeline} <= located

    assert load_exploration_run(repository, run.run_id) == run
    assert list_exploration_runs(repository) == (run,)
    stored = result.path.read_text(encoding="utf-8")
    assert not any(secret in stored for secret in SECRETS.values())

    excerpts = exploration_source_excerpts(repository, run)
    assert any(
        item.lines and "def mint_admission_pass(" in "\n".join(item.lines) for item in excerpts
    )
    replace_in(repository / "app" / "domain.py", "Usable as an effect probe.", "Edited since.")
    after = {
        item.source.location.path: item.lines
        for item in exploration_source_excerpts(repository, run)
    }
    assert after["app/domain.py"] is None

    result.path.write_text(stored.replace('"shortest_proven":true', '"shortest_proven":false', 1))
    with pytest.raises(ExplorationRunArtifactError):
        load_exploration_run(repository, run.run_id)
    with pytest.raises(InvalidExplorationRunIdError):
        load_exploration_run(repository, "../runs")


def test_hardened_merchant_survives_every_two_delivery_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, config = ticketing_merchant(tmp_path, monkeypatch, "hardened")
    run = explore_merchant(repository, config, max_depth=2).artifact
    assert run.outcome == ExplorationOutcome.NO_FAILURE_FOUND
    assert run.stop_reason == StopReason.ALL_SEQUENCES_TRIED
    assert len(run.trials) == run.planned_count


def test_undeclared_faults_are_left_out_and_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, config = ticketing_merchant(
        tmp_path, monkeypatch, "naive_fix", declare_faults=False
    )
    run = explore_merchant(repository, config, max_depth=1).artifact
    assert {(item.step, item.reason) for item in run.excluded_steps} == {
        (S.CRASH_AT_VALUE, ExclusionReason.CRASH_RECOVERY_UNDECLARED),
        (S.INFLIGHT_DUPLICATE, ExclusionReason.WORKER_DEPLOYMENT_UNDECLARED),
    }
    assert not {S.CRASH_AT_VALUE, S.REDELIVER, S.INFLIGHT_DUPLICATE} & set(run.allowed_steps)


def test_an_unreadable_callback_is_not_reported_as_a_missing_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hide_callback_fields(repository: Path) -> None:
        main_file = repository / "app" / "main.py"
        replace_in(
            main_file,
            "async def checkout_complete(request: Request) -> dict[str, bool | str]:\n"
            "    payload = await request.json()\n",
            "async def checkout_complete(\n"
            "    payload: dict = Depends(callback_fields),\n"
            ") -> dict[str, bool | str]:\n",
        )
        replace_in(
            main_file,
            '@app.post("/checkout/complete")',
            "async def callback_fields(request: Request) -> dict:\n"
            "    return await request.json()\n\n\n"
            '@app.post("/checkout/complete")',
        )
        replace_in(main_file, "from fastapi import ", "from fastapi import Depends, ")

    repository, config = ticketing_merchant(
        tmp_path, monkeypatch, "naive_fix", edit=hide_callback_fields
    )
    run = explore_merchant(repository, config, max_depth=1).artifact
    assert [(item.step, item.reason) for item in run.excluded_steps] == [
        (S.CALLBACK, ExclusionReason.CHECKOUT_CALLBACK_UNRESOLVED)
    ]


def test_exploration_refuses_missing_setup_and_mid_run_edits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, config = ticketing_merchant(tmp_path, monkeypatch, "naive_fix")
    with pytest.raises(ExplorationNotReadyError, match="WEBHOOK_PATH_NOT_FOUND"):
        explore_merchant(repository, config, webhook_path="/nowhere")

    def edit_midway(event: ProgressEventV1) -> None:
        if event.kind == ProgressKind.SEQUENCE_FINISHED:
            replace_in(repository / "app" / "domain.py", "Usable as an effect probe.", "Edited.")

    with pytest.raises(VerificationAuthorityChangedError):
        explore_merchant(repository, config, max_depth=1, on_progress=edit_midway)
    assert list_exploration_runs(repository) == ()

    monkeypatch.delenv("SG_DEMO_WEBHOOK_SECRET")
    with pytest.raises(ExplorationNotReadyError):
        explore_merchant(repository, config, max_depth=1)


def test_cli_exit_codes_separate_failure_clean_and_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repository, _ = ticketing_merchant(tmp_path, monkeypatch, "naive_fix")
    project = str(repository)
    assert main(["explore", project, "--depth", "1", "--ci"]) == 0
    assert "NO_FAILURE_FOUND" in capsys.readouterr().out
    summary = tmp_path / "summary.md"
    arguments = ["explore", project, "--depth", "2", "--ci", "--summary-file", str(summary)]
    assert main(arguments) == 1
    assert "the customer's browser returns from Checkout" in capsys.readouterr().out
    assert "## Sequence search: failure found" in summary.read_text(encoding="utf-8")
    assert "2. the customer's browser returns from Checkout" in summary.read_text(encoding="utf-8")
    assert main(["explore", project, "--budget-seconds", "0.001", "--ci", "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["outcome"] == "INCOMPLETE"
    assert main(["explore", project, "--depth", "2"]) == 0
    assert main(["explore", project, "--depth", "99", "--ci"]) == 3
