"""Shared helpers that run the bundled ticketing merchant in a private copy."""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from stateguard.application.applicability import confirm_merchant_policy
from stateguard.application.semantics import confirm_customer_value
from stateguard.contracts.config import (
    CrashRecoveryPolicy,
    FulfilmentPolicy,
    WorkerDeploymentPolicy,
)

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "ticketing_merchant"
VALUE_TARGET = "app.domain.mint_admission_pass"
PROBE = "app.domain.admission_passes_for"
SECRETS = {
    "SG_DEMO_WEBHOOK_SECRET": "sequence-webhook-sentinel",
    "SG_DEMO_CHECKOUT_SECRET": "sequence-checkout-sentinel",
    "SG_DEMO_SERVER_ORDER_ID": "order_sequence_sentinel",
}


def ticketing_merchant(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
    *,
    declare_faults: bool = True,
    edit: Callable[[Path], None] | None = None,
) -> tuple[Path, Path]:
    for name, value in SECRETS.items():
        monkeypatch.setenv(name, value)
    repository = tmp_path / "ticketing"
    shutil.copytree(
        EXAMPLE,
        repository,
        ignore=shutil.ignore_patterns(".stateguard", ".demo", "__pycache__"),
    )
    shutil.copyfile(repository / "templates" / f"main.{stage}.py", repository / "app" / "main.py")
    config = repository / "stateguard.yaml"
    shutil.copyfile(repository / "templates" / "stateguard.base.yaml", config)
    if edit is not None:
        edit(repository)
    asyncio.run(confirm_customer_value(repository, config, VALUE_TARGET))
    confirm_merchant_policy(
        repository,
        config,
        fulfilment=FulfilmentPolicy.CAPTURE_REQUIRED,
        crash_recovery=CrashRecoveryPolicy.WEBHOOK_REDELIVERY if declare_faults else None,
        worker_deployment=WorkerDeploymentPolicy.MULTIPLE_WORKERS if declare_faults else None,
    )
    return repository, config


def replace_in(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) >= 1, f"{path.name} no longer contains the edited text"
    path.write_text(text.replace(old, new), encoding="utf-8")
