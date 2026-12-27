"""Plain terminal rendering for typed StateGuard control results."""

from __future__ import annotations

from pydantic import BaseModel

from stateguard.applicability.contracts import ScenarioApplicabilityArtifact
from stateguard.application.progress import ProgressEventV1, ProgressKind
from stateguard.ci import CIGateReason, CIGateResultV1, VerificationResultCountsV1
from stateguard.control.contracts import (
    ConfigValidationV1,
    ProjectAnalysisV1,
    ProjectSetupV1,
    RunListV1,
    RunReportV1,
    SemanticOperationV1,
)
from stateguard.evidence.contracts import VerificationRun, VerificationRunSummary
from stateguard.explorer.contracts import (
    Counterexample,
    ExplorationOutcome,
    ExplorationRun,
    TrialState,
    ViolationKind,
)
from stateguard.failure_lab.contracts import ScenarioResultReasonCode, SequenceStep
from stateguard.failure_lab.sequence import delivery_count
from stateguard.runtime.contracts import RuntimeCapabilityArtifact


def json_text(model: BaseModel, *, indent: int | None = None) -> str:
    return model.model_dump_json(indent=indent)


def render_config_validation(result: ConfigValidationV1) -> tuple[str, ...]:
    return (
        "valid StateGuard configuration",
        f"project_id: {result.project_id}",
        f"config_schema_version: {result.config_schema_version}",
    )


def render_project_setup(result: ProjectSetupV1) -> tuple[str, ...]:
    lines = [
        "StateGuard project setup configured",
        f"project_id: {result.project_id}",
    ]
    if result.ai_provider is not None:
        lines.extend(
            (
                f"ai_provider: {result.ai_provider}",
                f"ai_model: {result.ai_model}",
                f"ai_api_key_env: {result.ai_api_key_env}",
            )
        )
        if result.ai_base_url is not None:
            lines.append(f"ai_base_url: {result.ai_base_url}")
    lines.append(f"runtime_mode: {result.runtime_mode.value}")
    if result.runtime is not None:
        lines.extend(
            f"runtime_env: {item.child_name}<-{item.host_name}"
            for item in result.runtime.environment_bindings
        )
        if result.runtime.target is not None:
            lines.append(f"runtime_target: {result.runtime.target.base_url}")
        lines.append(f"runtime_launch_configured: {str(result.runtime.launch_configured).lower()}")
    return tuple(lines)


def render_analysis(result: ProjectAnalysisV1) -> tuple[str, ...]:
    semantic_state = (
        result.semantics.state.value if result.semantics.state is not None else "UNMAPPED"
    )
    lines = [
        "StateGuard project analysis",
        f"project_id: {result.project_id}",
        f"source_completeness: {result.source_completeness.value}",
        f"indexed_files: {result.indexed_file_count}",
        f"indexed_symbols: {result.indexed_symbol_count}",
        f"graph_completeness: {result.graph_completeness.value}",
        f"graph_nodes: {sum(item.count for item in result.graph_nodes)}",
        f"graph_edges: {sum(item.count for item in result.graph_edges)}",
        f"semantic_state: {semantic_state}",
    ]
    if result.semantics.selected_symbol_id is not None:
        lines.append(f"customer_value_symbol: {result.semantics.selected_symbol_id}")
    fulfilment = result.policy.fulfilment
    late = result.policy.late_authorisation
    lines.append(
        "fulfilment_policy: "
        + (
            fulfilment.confirmed_policy.value
            if fulfilment.confirmed_policy is not None
            else "UNCONFIRMED"
        )
    )
    lines.append(
        "late_authorisation_policy: "
        + (late.confirmed_policy.value if late.confirmed_policy is not None else "UNCONFIRMED")
    )
    recovery = result.policy.crash_recovery
    deployment = result.policy.worker_deployment
    lines.append(
        "crash_recovery_policy: "
        + (
            recovery.confirmed_policy.value
            if recovery and recovery.confirmed_policy
            else "UNCONFIRMED"
        )
    )
    lines.append(
        "worker_deployment_policy: "
        + (
            deployment.confirmed_policy.value
            if deployment and deployment.confirmed_policy
            else "UNCONFIRMED"
        )
    )
    lines.extend(
        f"{scenario.scenario_id.value}: {scenario.state.value}"
        for scenario in result.applicability.scenarios
    )
    return tuple(lines)


def render_semantics(result: SemanticOperationV1) -> tuple[str, ...]:
    resolution = result.artifact.resolution
    lines = [
        "StateGuard semantic resolution",
        f"state: {resolution.state.value if resolution is not None else 'NO_RESOLUTION'}",
    ]
    if resolution is not None and resolution.selected_symbol_id is not None:
        lines.append(f"symbol_id: {resolution.selected_symbol_id}")
    lines.append(f"graph_fingerprint: {result.graph_fingerprint}")
    return tuple(lines)


def render_applicability(result: ScenarioApplicabilityArtifact) -> tuple[str, ...]:
    fulfilment = result.policy.fulfilment
    lines = ["StateGuard scenario applicability"]
    lines.append(f"policy_evidence: {fulfilment.evidence_status.value}")
    if fulfilment.suggested_policy is not None:
        lines.append(f"implementation_suggestion: {fulfilment.suggested_policy.value}")
        lines.append("confirmation_required: true")
    lines.extend(
        f"{scenario.scenario_id.value}: {scenario.state.value}" for scenario in result.scenarios
    )
    return tuple(lines)


def render_runtime(result: RuntimeCapabilityArtifact) -> tuple[str, ...]:
    lines = [
        "StateGuard runtime capability assessment",
        f"mode: {result.mode}",
        f"lifecycle: {result.lifecycle.value}",
    ]
    lines.extend(
        f"{ingress.binding.method} {ingress.binding.effective_path}: "
        f"{ingress.addressability.state.value}"
        for ingress in result.ingresses
    )
    if result.diagnostics:
        lines.append("diagnostics: " + ",".join(item.code.value for item in result.diagnostics))
    return tuple(lines)


def _summary_lines(summary: VerificationRunSummary) -> tuple[str, ...]:
    return (
        f"verified_pass: {summary.verified_pass}",
        f"verified_fail: {summary.verified_fail}",
        f"static_warning: {summary.static_warning}",
        f"needs_input: {summary.needs_input}",
        f"unverified: {summary.unverified}",
        f"not_applicable: {summary.not_applicable}",
        "dynamic_coverage: "
        f"{summary.dynamic_coverage_numerator}/{summary.dynamic_coverage_denominator}",
    )


def _ci_count_line(label: str, counts: VerificationResultCountsV1) -> str:
    return (
        f"{label}: verified_pass={counts.verified_pass} "
        f"verified_fail={counts.verified_fail} "
        f"static_warning={counts.static_warning} "
        f"needs_input={counts.needs_input} "
        f"unverified={counts.unverified} "
        f"not_applicable={counts.not_applicable}"
    )


def render_ci_gate(result: CIGateResultV1) -> tuple[str, ...]:
    lines = [
        f"StateGuard CI gate: {result.status.value}",
        f"reason: {result.reason.value}",
        f"run_id: {result.run_id}",
        _ci_count_line("all_checks", result.all_check_counts),
        _ci_count_line("core_checks", result.core_check_counts),
        f"applicable_core_checks: {result.applicable_core_check_count}",
        f"proven_failures: {result.proven_failure_count}",
        f"core_not_proven: {result.core_not_proven_count}",
    ]
    if result.blocking_checks:
        lines.append("blocking_checks:")
        lines.extend(
            f"- {check.scenario_id.value} {check.assertion_key} "
            f"role={check.role.value} check_key={check.check_key} "
            f"result={check.result.value} reason={check.reason.value}"
            for check in result.blocking_checks
        )
    else:
        lines.append("blocking_checks: none")
    lines.extend(
        (
            f"artifact: .stateguard/runs/{result.run_id}/run.json",
            f"exit_code: {result.exit_code}",
        )
    )
    return tuple(lines)


def render_verification(result: VerificationRun) -> tuple[str, ...]:
    return (
        "StateGuard verification completed",
        f"run_id: {result.run_id}",
        *_summary_lines(result.summary),
        f"findings: {len(result.findings)}",
        f"artifact: .stateguard/runs/{result.run_id}/run.json",
    )


_STEP_TEXT = {
    SequenceStep.CAPTURED: "Razorpay delivers payment.captured",
    SequenceStep.DUPLICATE: "Razorpay delivers the same event again",
    SequenceStep.AUTHORIZED: "Razorpay delivers payment.authorized",
    SequenceStep.CALLBACK: "the customer's browser returns from Checkout",
    SequenceStep.CRASH_AT_VALUE: "payment.captured arrives and the worker dies as it fulfils",
    SequenceStep.REDELIVER: "Razorpay redelivers the event to a restarted worker",
    SequenceStep.INFLIGHT_DUPLICATE: (
        "payment.captured arrives, and a duplicate reaches a second worker mid-fulfilment"
    ),
}


def render_progress(event: ProgressEventV1) -> str | None:
    if event.kind != ProgressKind.SEQUENCE_FINISHED or event.result is None:
        return None
    path = " > ".join(item.value for item in event.steps)
    state = (
        "NOT REACHED"
        if event.reason == ScenarioResultReasonCode.VALUE_FAULT_NOT_REACHED
        else event.result.value
    )
    return f"[{event.completed}/{event.total}] {state}  {path}"


def _violation_text(item: Counterexample) -> str:
    if item.violation == ViolationKind.LOST_VALUE:
        return "the customer paid and received nothing"
    return f"value was delivered {item.delivered_count} times for one payment"


_GATE_HEADLINES = {
    CIGateReason.REQUIRED_CHECKS_PASSED: "required checks passed",
    CIGateReason.PROVEN_FAILURE: "proven failure",
    CIGateReason.REQUIRED_CHECKS_NOT_PROVEN: "required checks not proven",
    CIGateReason.NO_APPLICABLE_REQUIRED_CHECKS: "nothing to verify",
}
_EXPLORATION_HEADLINES = {
    ExplorationOutcome.COUNTEREXAMPLE_FOUND: "failure found",
    ExplorationOutcome.NO_FAILURE_FOUND: "no failure found",
    ExplorationOutcome.INCOMPLETE: "incomplete, not a pass",
}


def render_exploration(result: ExplorationRun) -> tuple[str, ...]:
    lines = [
        f"StateGuard exploration: {result.outcome.value}",
        f"run_id: {result.run_id}",
        f"webhook: {result.target.webhook_path}",
        f"callback: {result.target.callback_path or 'none'}",
        f"customer_value: {result.target.customer_value_name}",
        f"sequences_tried: {len(result.trials)} of {result.planned_count} "
        f"(up to {result.max_depth} deliveries)",
        f"stopped: {result.stop_reason.value}",
    ]
    lines.extend(
        f"excluded: {item.step.value} ({item.reason.value})" for item in result.excluded_steps
    )
    lines.extend(f"unexplored_webhook: {item}" for item in result.unexplored_webhook_paths)
    unreached = sum(item.state == TrialState.NOT_REALIZED for item in result.trials)
    if unreached:
        lines.append(f"fault_point_not_reached: {unreached}")
    unproven = sum(item.state == TrialState.UNVERIFIED for item in result.trials)
    if unproven:
        lines.append(f"unverified_sequences: {unproven}")
    for item in result.counterexamples:
        outcome = _violation_text(item)
        shortest = "shortest" if item.shortest_proven else "a shorter one may exist"
        count = delivery_count(item.steps)
        lines.append(f"counterexample ({count} deliveries, {shortest}): {outcome}")
        lines.extend(
            f"  {index}. {_STEP_TEXT[step]}" for index, step in enumerate(item.steps, start=1)
        )
    lines.append(f"artifact: .stateguard/explorations/{result.run_id}/run.json")
    return tuple(lines)


def summarize_ci_gate(result: CIGateResultV1) -> str:
    """Markdown for a pull request summary."""

    counts = result.all_check_counts
    lines = [
        f"## StateGuard: {_GATE_HEADLINES[result.reason]}",
        "",
        f"{counts.verified_pass} passed, {counts.verified_fail} failed, "
        f"{counts.unverified + counts.needs_input + counts.static_warning} not proven, "
        f"{counts.not_applicable} not applicable.",
    ]
    if result.blocking_checks:
        lines += ["", "| Scenario | Check | Result | Reason |", "|---|---|---|---|"]
        lines += [
            f"| {item.scenario_id.value} | {_words(item.assertion_key)} "
            f"| {item.result.value} | {_words(item.reason.value)} |"
            for item in result.blocking_checks
        ]
    return "\n".join(lines) + "\n"


def summarize_exploration(result: ExplorationRun) -> str:
    """Markdown for a pull request summary."""

    lines = [
        f"## Sequence search: {_EXPLORATION_HEADLINES[result.outcome]}",
        "",
        f"Tried {len(result.trials)} of {result.planned_count} sequences, "
        f"up to {result.max_depth} deliveries each.",
    ]
    for item in result.counterexamples:
        lines += ["", f"**{_violation_text(item)[0].upper()}{_violation_text(item)[1:]}:**", ""]
        lines += [f"{index}. {_STEP_TEXT[step]}" for index, step in enumerate(item.steps, start=1)]
    if result.excluded_steps:
        lines += ["", "Not covered:", ""]
        lines += [
            f"- {_words(item.step.value)}: {_words(item.reason.value)}"
            for item in result.excluded_steps
        ]
    return "\n".join(lines) + "\n"


def _words(identifier: str) -> str:
    return identifier.replace("_", " ").lower()


def render_run_list(result: RunListV1) -> tuple[str, ...]:
    if not result.runs:
        return ("No StateGuard verification runs found.",)
    lines = ["StateGuard verification runs"]
    lines.extend(
        f"{item.run_id} {item.completed_at.isoformat()} findings={item.finding_count} "
        f"verified_fail={item.summary.verified_fail}"
        for item in result.runs
    )
    return tuple(lines)


def render_run_report(result: RunReportV1) -> tuple[str, ...]:
    lines = [
        "StateGuard verification run",
        f"run_id: {result.run_id}",
        f"status: {result.status.value}",
        *_summary_lines(result.summary),
        f"findings: {len(result.findings)}",
    ]
    lines.extend(
        f"{check.scenario_id.value} {check.assertion_key}: {check.result.value}"
        for check in result.checks
    )
    return tuple(lines)
