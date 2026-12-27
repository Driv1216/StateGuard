from __future__ import annotations

from pathlib import Path

import pytest

from stateguard.evidence.contracts import VerificationRun
from stateguard.failure_lab.contracts import VerificationResultState as State
from stateguard.remediation.comparison import compare_runs
from stateguard.remediation.contracts import CheckChangeKind as Kind

STORED = Path(__file__).resolve().parents[1] / "fixtures" / "runs" / "schema_v3.json"


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        (State.VERIFIED_PASS, State.VERIFIED_FAIL, Kind.NEW_FAILURE),
        (None, State.VERIFIED_FAIL, Kind.NEW_FAILURE),
        (State.VERIFIED_FAIL, State.VERIFIED_FAIL, Kind.STILL_FAILING),
        (State.VERIFIED_FAIL, State.VERIFIED_PASS, Kind.RESOLVED),
        (State.VERIFIED_FAIL, State.UNVERIFIED, Kind.NO_LONGER_PROVEN),
        (State.VERIFIED_FAIL, None, Kind.NO_LONGER_PROVEN),
        (State.VERIFIED_PASS, State.UNVERIFIED, Kind.OTHER_CHANGE),
        (State.VERIFIED_PASS, State.VERIFIED_PASS, Kind.UNCHANGED),
    ],
)
def test_changes_are_classified_by_exact_key(
    before: State | None, after: State | None, expected: Kind
) -> None:
    run = VerificationRun.model_validate_json(STORED.read_text(encoding="utf-8"))
    check = run.checks[0]

    def side(result: State | None) -> VerificationRun:
        checks = () if result is None else (check.model_copy(update={"result": result}),)
        return run.model_copy(update={"checks": checks})

    (change,) = compare_runs(side(before), side(after)).changes
    assert (change.check_key, change.change) == (check.check_key, expected)
    assert (change.before, change.after) == (before, after)
