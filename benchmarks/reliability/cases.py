"""Load the ground truth and build each benchmark merchant."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MERCHANTS = ROOT / "merchants"
GROUND_TRUTH = ROOT / "ground_truth.json"
# Editing any of these after the freeze changes what the score means.
FROZEN = ("ground_truth.json", "cases.py", "oracle.py", "oracle_worker.py", "score.py", "merchants")

SECRETS = {
    "MERCHANT_WEBHOOK_SECRET": "benchmark-webhook-secret",
    "MERCHANT_CHECKOUT_SECRET": "benchmark-checkout-secret",
    "MERCHANT_SERVER_ORDER_ID": "order_benchmark",
}


@dataclass(frozen=True)
class Case:
    case_id: str
    family: str
    # "BUG" or "CORRECT".
    kind: str
    # DUPLICATE, LOST or FORGED for a bug.
    violation: str | None
    # The shortest known way to show the bug, in the oracle's own words.
    witness: tuple[str, ...]
    deliveries: int | None
    # Whether StateGuard's documented steps and faults can express the witness.
    in_scope: bool
    workers: str
    target: str
    counter: str
    webhook: str
    callback: str | None
    callback_format: str
    probe: str | None
    note: str

    def build(self, destination: Path) -> Path:
        """The family's base app with this case's changed files on top."""

        family = MERCHANTS / self.family
        ignore = shutil.ignore_patterns("__pycache__", "data")
        shutil.copytree(family / "base", destination, ignore=ignore)
        variant = self.case_id.removeprefix(f"{self.family}_")
        if variant != "correct":
            shutil.copytree(family / variant, destination, ignore=ignore, dirs_exist_ok=True)
        return destination


def load_cases() -> tuple[Case, ...]:
    document = json.loads(GROUND_TRUTH.read_text(encoding="utf-8"))
    cases = []
    for item in document["cases"]:
        merged = {**document["families"][item["family"]], **item}
        merged["witness"] = tuple(merged.get("witness", ()))
        cases.append(
            Case(
                violation=merged.pop("violation", None),
                deliveries=merged.pop("deliveries", None),
                in_scope=merged.pop("in_scope", True),
                workers=merged.pop("workers", "MULTIPLE_WORKERS"),
                probe=merged.pop("probe", None),
                callback_format=merged.pop("callback_format", "json"),
                **merged,
            )
        )
    return tuple(cases)


def benchmark_fingerprint() -> str:
    digest = hashlib.sha256()
    for name in FROZEN:
        path = ROOT / name
        files = [path] if path.is_file() else sorted(path.rglob("*.py"))
        for file in files:
            digest.update(file.relative_to(ROOT).as_posix().encode() + b"\0")
            digest.update(file.read_bytes() + b"\0")
    return digest.hexdigest()
