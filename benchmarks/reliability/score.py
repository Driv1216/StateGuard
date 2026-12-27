"""Score StateGuard against the frozen ground truth.

Three ways of using it are compared on the same merchants: the original fixed scenarios
(SG-01 to SG-08), every named scenario (SG-01 to SG-11) and the sequence explorer.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import statistics
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from cases import GROUND_TRUTH, ROOT, SECRETS, Case, benchmark_fingerprint, load_cases

DEPTH = 3
BUDGET_SECONDS = 180.0
FIRST_EIGHT = {f"SG-0{number}" for number in range(1, 9)}
ARMS = ("first_eight", "named", "explorer", "combined")
ARM_LABELS = {
    "first_eight": "SG-01 to SG-08",
    "named": "SG-01 to SG-11",
    "explorer": "Explorer",
    "combined": "Everything",
}
CONFIG = """schema_version: 2
project:
  id: sgproj_be5c0000000000000000000000000000
  source_root: .
  framework: fastapi
  app_target: app.main:app
analysis:
  include: ["**/*.py"]
  exclude: [".stateguard/**", "data/**"]
runtime:
  mode: managed
  working_directory: .
  startup_timeout_seconds: 30
  request_timeout_seconds: 10
  shutdown_timeout_seconds: 5
  env_from_host:
    STATEGUARD_TEST_WEBHOOK_SECRET: MERCHANT_WEBHOOK_SECRET
    MERCHANT_WEBHOOK_SECRET: MERCHANT_WEBHOOK_SECRET
    STATEGUARD_TEST_RAZORPAY_KEY_SECRET: MERCHANT_CHECKOUT_SECRET
    MERCHANT_CHECKOUT_SECRET: MERCHANT_CHECKOUT_SECRET
    STATEGUARD_TEST_SERVER_ORDER_ID: MERCHANT_SERVER_ORDER_ID
    MERCHANT_SERVER_ORDER_ID: MERCHANT_SERVER_ORDER_ID
"""


def evaluate(directory: Path, target: str, workers: str, probe: str | None) -> dict:
    """Configure one merchant as its owner would, then verify and explore it."""

    from stateguard.application.control import ControlOperationError, StateGuardControl
    from stateguard.application.semantics import confirm_customer_value
    from stateguard.contracts.config import (
        CrashRecoveryPolicy,
        FulfilmentPolicy,
        WorkerDeploymentPolicy,
    )

    os.environ.update(SECRETS)
    config = directory / "stateguard.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    control = StateGuardControl(directory)
    asyncio.run(confirm_customer_value(directory, config, target))
    control.confirm_policy(
        fulfilment=FulfilmentPolicy.CAPTURE_REQUIRED,
        crash_recovery=CrashRecoveryPolicy.WEBHOOK_REDELIVERY,
        worker_deployment=WorkerDeploymentPolicy(workers),
    )
    if probe is not None:
        control.confirm_effect_probe(probe)
    run = control.verify()
    checks = [
        {
            "scenario": item.scenario_id.value,
            "assertion": item.assertion_key,
            "result": item.result.value,
            "reason": item.reason.value,
        }
        for item in run.checks
    ]
    try:
        found = control.explore(max_depth=DEPTH, budget_seconds=BUDGET_SECONDS)
    except ControlOperationError as error:
        return {"checks": checks, "exploration": {"error": error.error.code.value}}
    first = found.counterexamples[0] if found.counterexamples else None
    elapsed = 0
    for trial in found.trials:
        elapsed += trial.duration_ms
        if first and trial.ordinal == first.trial_ordinal:
            break
    states = [trial.state.value for trial in found.trials]
    return {
        "checks": checks,
        "exploration": {
            "outcome": found.outcome.value,
            "stop_reason": found.stop_reason.value,
            "planned": found.planned_count,
            "tried": len(found.trials),
            "states": {state: states.count(state) for state in sorted(set(states))},
            "counterexample": [step.value for step in first.steps] if first else None,
            "violation": first.violation.value if first else None,
            "deliveries": _deliveries(first.steps) if first else None,
        },
        "timing": {"to_counterexample_ms": elapsed if first else None, "search_ms": elapsed},
    }


def _deliveries(steps: tuple) -> int:
    from stateguard.failure_lab.sequence import delivery_count

    return delivery_count(steps)


def run_case(case: Case) -> dict:
    with tempfile.TemporaryDirectory() as temporary:
        directory = case.build(Path(temporary).resolve() / "merchant")
        try:
            return evaluate(directory, case.target, case.workers, case.probe)
        except Exception as error:  # noqa: BLE001 - a crash is a result, not a reason to stop
            return {"crashed": f"{type(error).__name__}: {error}"[:300]}


def failures(result: dict) -> dict[str, bool]:
    """Whether each way of using StateGuard reported a proven failure."""

    failed = {
        item["scenario"] for item in result.get("checks", ()) if item["result"] == "VERIFIED FAIL"
    }
    explorer = bool(result.get("exploration", {}).get("counterexample"))
    named = bool(failed)
    return {
        "first_eight": bool(failed & FIRST_EIGHT),
        "named": named,
        "explorer": explorer,
        "combined": named or explorer,
    }


def summarise(cases: tuple[Case, ...], results: dict[str, dict]) -> dict:
    bugs = [case for case in cases if case.kind == "BUG"]
    scoped = [case for case in bugs if case.in_scope]
    correct = [case for case in cases if case.kind == "CORRECT"]
    found = {case.case_id: failures(results[case.case_id]) for case in cases}
    arms = {
        arm: {
            "detected": sum(found[case.case_id][arm] for case in bugs),
            "detected_in_scope": sum(found[case.case_id][arm] for case in scoped),
            "false_positives": sum(found[case.case_id][arm] for case in correct),
        }
        for arm in ARMS
    }
    checks = [item for result in results.values() for item in result.get("checks", ())]
    judged = [item for item in checks if item["result"] != "NOT APPLICABLE"]
    unproven = [item for item in judged if item["result"] in {"UNVERIFIED", "NEEDS INPUT"}]
    explorations = [
        result["exploration"]
        for result in results.values()
        if "states" in result.get("exploration", {})
    ]
    tried = sum(item["tried"] for item in explorations)
    timings = [result["timing"] for result in results.values() if "timing" in result]
    search_ms = sum(item["search_ms"] for item in timings)
    to_failure = [
        item["to_counterexample_ms"] for item in timings if item["to_counterexample_ms"] is not None
    ]
    shortest = [
        results[case.case_id]["exploration"]["deliveries"] == case.deliveries
        for case in bugs
        if found[case.case_id]["explorer"] and case.violation != "FORGED"
    ]
    return {
        "bugs": len(bugs),
        "bugs_in_scope": len(scoped),
        "correct": len(correct),
        "arms": arms,
        "checks_judged": len(judged),
        "checks_unproven": len(unproven),
        "sequences_tried": tried,
        "sequences_unverified": sum(item["states"].get("UNVERIFIED", 0) for item in explorations),
        "sequences_per_second": round(tried / (search_ms / 1000), 2) if search_ms else None,
        "median_seconds_to_counterexample": round(statistics.median(to_failure) / 1000, 2)
        if to_failure
        else None,
        "shortest_counterexamples": [sum(shortest), len(shortest)],
    }


def judge_gates(gates: dict, summary: dict, identical: int) -> dict[str, bool]:
    combined = summary["arms"]["combined"]
    shortest, counterexamples = summary["shortest_counterexamples"]
    extra = combined["detected"] - summary["arms"]["first_eight"]["detected"]
    return {
        "false_positives_max": combined["false_positives"] <= gates["false_positives_max"],
        "in_scope_detection_min": combined["detected_in_scope"] / summary["bugs_in_scope"]
        >= gates["in_scope_detection_min"],
        "extra_bugs_over_first_eight_scenarios_min": extra
        >= gates["extra_bugs_over_first_eight_scenarios_min"],
        "shortest_counterexample_rate_min": counterexamples > 0
        and shortest / counterexamples >= gates["shortest_counterexample_rate_min"],
        "identical_repeat_runs": identical >= gates["identical_repeat_runs"],
    }


def report(document: dict, cases: tuple[Case, ...]) -> str:
    summary, results = document["summary"], document["results"]
    lines = [
        "# Reliability benchmark results",
        "",
        f"Generated by `score.py` from `results.json`. StateGuard commit `{document['commit']}`, "
        f"benchmark fingerprint `{document['benchmark_fingerprint'][:16]}`.",
        "",
        f"| Method | Bugs found (of {summary['bugs']}) "
        f"| In-scope bugs found (of {summary['bugs_in_scope']}) "
        f"| False positives (of {summary['correct']} correct merchants) |",
        "|---|---|---|---|",
    ]
    for arm in ARMS:
        row = summary["arms"][arm]
        lines.append(
            f"| {ARM_LABELS[arm]} | {row['detected']} | {row['detected_in_scope']} "
            f"| {row['false_positives']} |"
        )
    shortest, counterexamples = summary["shortest_counterexamples"]
    lines += [
        "",
        f"- Unproven checks: {summary['checks_unproven']} of {summary['checks_judged']} "
        "that applied (`UNVERIFIED` or `NEEDS INPUT`)",
        f"- Unproven sequences: {summary['sequences_unverified']} of {summary['sequences_tried']}",
        f"- Shortest possible counterexample: {shortest} of {counterexamples}",
        f"- Median time to a counterexample: {summary['median_seconds_to_counterexample']} s",
        f"- Speed: {summary['sequences_per_second']} sequences per second for each merchant, "
        f"with {document['parallel_merchants']} merchants tested at once",
        "",
        "| Gate, set before the first run | Result |",
        "|---|---|",
        *(
            f"| `{name}` = {document['gates'][name]} | {'met' if met else 'MISSED'} |"
            for name, met in document["gates_met"].items()
        ),
        "",
        "| Merchant | Truth | Failed checks | Explorer |",
        "|---|---|---|---|",
    ]
    for case in cases:
        result = results[case.case_id]
        failed = sorted(
            {i["scenario"] for i in result.get("checks", ()) if i["result"] == "VERIFIED FAIL"}
        )
        found = result.get("exploration", {})
        steps = found.get("counterexample")
        explorer = " > ".join(steps) if steps else found.get("outcome", found.get("error", "-"))
        truth = "correct" if case.kind == "CORRECT" else case.violation.lower()
        if not case.in_scope:
            truth += ", out of scope"
        lines.append(f"| `{case.case_id}` | {truth} | {', '.join(failed) or 'none'} | {explorer} |")
    return "\n".join(lines) + "\n"


def outcomes(result: dict) -> dict:
    return {key: value for key, value in result.items() if key != "timing"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True, help="commit being scored")
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--parallel", type=int, default=4)
    arguments = parser.parse_args()
    cases = load_cases()
    gates = json.loads(GROUND_TRUTH.read_text(encoding="utf-8"))["gates"]
    runs = []
    for _ in range(arguments.repeats):
        with ProcessPoolExecutor(arguments.parallel) as pool:
            answers = pool.map(run_case, cases)
            runs.append(dict(zip((case.case_id for case in cases), answers, strict=True)))
    first = runs[0]
    identical = sum(
        all(outcomes(run[name]) == outcomes(first[name]) for name in first) for run in runs
    )
    summary = summarise(cases, first)
    document = {
        "schema_version": 1,
        "completed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": arguments.commit,
        "benchmark_fingerprint": benchmark_fingerprint(),
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.machine()}",
        "depth": DEPTH,
        "parallel_merchants": arguments.parallel,
        "identical_runs": identical,
        "gates": gates,
        "gates_met": judge_gates(gates, summary, identical),
        "summary": summary,
        "results": first,
    }
    text = json.dumps(document, indent=1) + "\n"
    (ROOT / "results.json").write_text(text, encoding="utf-8")
    (ROOT / "RESULTS.md").write_text(report(document, cases), encoding="utf-8")
    print(report(document, cases))
    return 0


if __name__ == "__main__":
    sys.exit(main())
