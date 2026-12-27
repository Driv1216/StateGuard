"""Prepare a private copy of the bundled ticketing merchant with its setup confirmed."""

from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path

from stateguard.application.control import StateGuardControl
from stateguard.application.semantics import confirm_customer_value
from stateguard.contracts.config import (
    CrashRecoveryPolicy,
    FulfilmentPolicy,
    WorkerDeploymentPolicy,
)

REPOSITORY = Path(__file__).resolve().parents[1]
EXAMPLE = REPOSITORY / "examples" / "ticketing_merchant"
SECRETS = {
    "SG_DEMO_WEBHOOK_SECRET": "recorded-demo-webhook-value",
    "SG_DEMO_CHECKOUT_SECRET": "recorded-demo-checkout-value",
    "SG_DEMO_SERVER_ORDER_ID": "order_recorded_demo",
}


def copy_merchant(directory: Path) -> Path:
    os.environ.update(SECRETS)
    merchant = directory.resolve() / "ticketing_merchant"
    ignore = shutil.ignore_patterns(".stateguard", ".demo", "__pycache__")
    shutil.copytree(EXAMPLE, merchant, ignore=ignore)
    shutil.copyfile(merchant / "templates" / "stateguard.base.yaml", merchant / "stateguard.yaml")
    return merchant


def enter_stage(merchant: Path, stage: str) -> StateGuardControl:
    """Switch the app to one demo stage and confirm its meaning and policy again."""

    shutil.copyfile(merchant / "templates" / f"main.{stage}.py", merchant / "app" / "main.py")
    config = merchant / "stateguard.yaml"
    asyncio.run(confirm_customer_value(merchant, config, "app.domain.mint_admission_pass"))
    control = StateGuardControl(merchant)
    control.confirm_policy(
        fulfilment=FulfilmentPolicy.CAPTURE_REQUIRED,
        crash_recovery=CrashRecoveryPolicy.WEBHOOK_REDELIVERY,
        worker_deployment=WorkerDeploymentPolicy.MULTIPLE_WORKERS,
    )
    return control
