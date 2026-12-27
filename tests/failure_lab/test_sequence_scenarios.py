"""SG-09 to SG-11 against real worker processes, including every way to prove nothing."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from ticketing_support import PROBE, SECRETS, VALUE_TARGET, replace_in, ticketing_merchant

from stateguard.applicability.contracts import FIRST_GENERATION_SCENARIOS, ScenarioId
from stateguard.application.applicability import analyze_applicability, confirm_merchant_policy
from stateguard.application.effect_probe import InvalidEffectProbeError, confirm_effect_probe
from stateguard.application.semantics import confirm_customer_value
from stateguard.application.sequence import (
    SequenceContext,
    build_sequence_context,
    execute_sequence_scenario,
    run_sequence,
)
from stateguard.application.verification import create_verification_run
from stateguard.contracts.config import (
    CrashRecoveryPolicy,
    FulfilmentPolicy,
    WorkerDeploymentPolicy,
)
from stateguard.contracts.identity import canonical_json
from stateguard.evidence.contracts import VerificationRun
from stateguard.failure_lab.contracts import (
    InflightOverlap,
    ScenarioResultReasonCode,
    SequenceStep,
    ValueMeasure,
    VerificationResultState,
)
from stateguard.runtime.session import ManagedRuntimeSession
from stateguard.workspace.run_artifacts import load_verification_run

S = SequenceStep
Reason = ScenarioResultReasonCode
P = VerificationResultState.VERIFIED_PASS
F = VerificationResultState.VERIFIED_FAIL
U = VerificationResultState.UNVERIFIED


def _results(run: VerificationRun, scenario: ScenarioId) -> set[VerificationResultState]:
    return {item.result for item in run.checks if item.scenario_id == scenario}


def _context(repository: Path, config: Path) -> SequenceContext:
    analyzed = analyze_applicability(repository, config)
    instance = next(
        item
        for scenario in analyzed.artifact.scenarios
        if scenario.scenario_id == ScenarioId.SG_09
        for item in scenario.instances
    )
    assert instance.normal_control_id is not None
    context = build_sequence_context(
        repository,
        config,
        analyzed=analyzed,
        webhook_control_id=instance.normal_control_id,
        callback_control_id=instance.companion_control_id,
    )
    assert isinstance(context, SequenceContext)
    return context


@pytest.mark.parametrize(
    ("stage", "sg02", "sg09", "sg10", "sg11"),
    [
        ("vulnerable", F, F, P, F),
        ("naive_fix", P, F, F, P),
        ("hardened", P, P, P, P),
    ],
)
def test_three_demo_stages_reach_their_expected_verdicts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
    sg02: VerificationResultState,
    sg09: VerificationResultState,
    sg10: VerificationResultState,
    sg11: VerificationResultState,
) -> None:
    repository, config = ticketing_merchant(tmp_path, monkeypatch, stage)
    run = create_verification_run(repository, config).artifact
    assert _results(run, ScenarioId.SG_02) == {sg02}
    assert _results(run, ScenarioId.SG_09) == {sg09}
    assert _results(run, ScenarioId.SG_10) == {sg10}
    assert _results(run, ScenarioId.SG_11) == {sg11}
    if stage != "vulnerable":
        assert not any(
            item.result in {F, U}
            for item in run.checks
            if item.scenario_id in FIRST_GENERATION_SCENARIOS
        )
    assert load_verification_run(repository, run.run_id) == run
    serialized = canonical_json(run)
    assert not any(secret in serialized for secret in SECRETS.values())


def test_undeclared_policies_ask_instead_of_assuming(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, config = ticketing_merchant(
        tmp_path, monkeypatch, "naive_fix", declare_faults=False
    )
    artifact = analyze_applicability(repository, config).artifact
    for scenario in artifact.scenarios:
        if scenario.scenario_id not in {ScenarioId.SG_10, ScenarioId.SG_11}:
            continue
        for instance in scenario.instances:
            (result,) = execute_sequence_scenario(
                repository,
                config,
                scenario_id=scenario.scenario_id,
                scenario_instance_id=instance.instance_id,
                expected_applicability_fingerprint=artifact.applicability_fingerprint,
            )
            assert result.result == VerificationResultState.NEEDS_INPUT
            assert result.request_observations == ()


def test_faults_that_never_reach_the_target_prove_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def skip_value(repository: Path) -> None:
        replace_in(
            repository / "app" / "main.py",
            '    if event == "payment.captured":\n',
            '    if event == "payment.captured" and payment_id == "never":\n',
        )

    repository, config = ticketing_merchant(tmp_path, monkeypatch, "naive_fix", edit=skip_value)
    context = _context(repository, config)
    for steps in ((S.CRASH_AT_VALUE, S.REDELIVER), (S.INFLIGHT_DUPLICATE,)):
        trial = run_sequence(context, steps)
        assert trial.judgement is None
        assert trial.failure == Reason.VALUE_FAULT_NOT_REACHED


def test_a_hold_that_outlives_its_deadline_proves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, config = ticketing_merchant(tmp_path, monkeypatch, "naive_fix")
    replace_in(config, "request_timeout_seconds: 10", "request_timeout_seconds: 2")
    context = _context(repository, config)
    monkeypatch.setattr(ManagedRuntimeSession, "release_hold", lambda self: None)
    trial = run_sequence(context, (S.INFLIGHT_DUPLICATE,))
    assert trial.judgement is None
    assert trial.failure is not None


def test_inflight_evidence_says_how_the_duplicate_was_handled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, config = ticketing_merchant(tmp_path, monkeypatch, "hardened")
    trial = run_sequence(_context(repository, config), (S.INFLIGHT_DUPLICATE,))
    assert trial.judgement is not None
    assert trial.judgement.result == P
    # The hardened merchant makes the second worker wait on the first one's transaction.
    assert trial.judgement.outcome.overlap == InflightOverlap.WAITED_DURING_HOLD
    assert len(trial.workers) == 2


def _idempotent_target(repository: Path) -> None:
    replace_in(
        repository / "app" / "domain.py",
        "    pass_id = record_admission_pass(payment_id, connection)\n",
        "    if count_admission_passes(payment_id):\n"
        '        return {"payment_id": payment_id, "admission_pass_id": 0}\n'
        "    pass_id = record_admission_pass(payment_id, connection)\n",
    )


def test_probe_clears_an_idempotent_target_without_hiding_real_duplicates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "safe").mkdir()
    repository, config = ticketing_merchant(
        tmp_path / "safe", monkeypatch, "vulnerable", edit=_idempotent_target
    )
    assert _results(create_verification_run(repository, config).artifact, ScenarioId.SG_02) == {F}
    confirm_effect_probe(repository, config, PROBE)
    run = create_verification_run(repository, config).artifact
    for scenario in (ScenarioId.SG_02, ScenarioId.SG_03, ScenarioId.SG_09):
        assert _results(run, scenario) == {P}
    duplicate = next(item for item in run.checks if item.scenario_id == ScenarioId.SG_02)
    outcome = duplicate.runtime_evidence.sequence_outcome
    assert outcome is not None
    assert (outcome.measure, outcome.delivered_count) == (ValueMeasure.EFFECT_PROBE, 1)
    assert outcome.target_returned_count == 2

    (tmp_path / "unsafe").mkdir()
    repository, config = ticketing_merchant(tmp_path / "unsafe", monkeypatch, "vulnerable")
    confirm_effect_probe(repository, config, PROBE)
    run = create_verification_run(repository, config).artifact
    assert _results(run, ScenarioId.SG_02) == {F}
    assert _results(run, ScenarioId.SG_09) == {F}


@pytest.mark.parametrize("breakage", ["changed", "raises"])
def test_an_unusable_probe_never_produces_a_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, breakage: str
) -> None:
    def raise_in_probe(repository: Path) -> None:
        if breakage == "raises":
            replace_in(
                repository / "app" / "domain.py",
                "    return count_admission_passes(payment_id)\n",
                '    raise RuntimeError("probe is broken")\n',
            )

    repository, config = ticketing_merchant(tmp_path, monkeypatch, "hardened", edit=raise_in_probe)
    confirm_effect_probe(repository, config, PROBE)
    if breakage == "changed":
        replace_in(repository / "app" / "domain.py", "Usable as an effect probe.", "Edited since.")
        asyncio.run(confirm_customer_value(repository, config, VALUE_TARGET))
        confirm_merchant_policy(
            repository,
            config,
            fulfilment=FulfilmentPolicy.CAPTURE_REQUIRED,
            crash_recovery=CrashRecoveryPolicy.WEBHOOK_REDELIVERY,
            worker_deployment=WorkerDeploymentPolicy.MULTIPLE_WORKERS,
        )
    run = create_verification_run(repository, config).artifact
    expected = (
        Reason.EFFECT_PROBE_STALE if breakage == "changed" else Reason.EFFECT_PROBE_UNAVAILABLE
    )
    sequence_checks = [
        item for item in run.checks if item.scenario_id not in FIRST_GENERATION_SCENARIOS
    ]
    assert {item.result for item in sequence_checks} == {U}
    assert {item.reason for item in sequence_checks} == {expected}


def test_probe_must_be_a_function_other_than_the_value_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, config = ticketing_merchant(tmp_path, monkeypatch, "naive_fix")
    for selector in (VALUE_TARGET, "app.domain", "app.domain.missing"):
        with pytest.raises(InvalidEffectProbeError):
            confirm_effect_probe(repository, config, selector)
