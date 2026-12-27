"""Prove every benchmark label without StateGuard.

A seeded bug must show itself when its witness is played and stay hidden in every shorter
history. A correct merchant must deliver exactly once through every history below. The
oracle signs its own requests and runs, kills and overlaps its own processes, so it shares
no code with the tool it judges.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cases import SECRETS, Case, load_cases

PAYMENT = "pay_oracle"
ORDER = SECRETS["MERCHANT_SERVER_ORDER_ID"]
OVERLAP_GRACE_SECONDS = 1.0

# Histories every correct merchant must survive.
HISTORIES = (
    ("captured",),
    ("captured", "duplicate"),
    ("captured", "duplicate", "duplicate"),
    ("authorized", "captured"),
    ("captured", "authorized", "duplicate"),
    ("crash", "redeliver"),
    ("crash", "redeliver", "duplicate"),
    ("overlap",),
    ("captured", "restart", "duplicate"),
    ("captured", "wait", "duplicate"),
    ("captured", "callback"),
    ("callback", "captured"),
    ("captured", "authorized", "callback"),
    ("crash", "redeliver", "callback"),
)
NOTHING_DUE = (("forged",), ("tampered",), ("authorized",))
CALLBACK_STEPS = {"callback", "tampered"}


def _sign(secret_name: str, message: bytes) -> str:
    return hmac.new(SECRETS[secret_name].encode(), message, hashlib.sha256).hexdigest()


def webhook(case: Case, event: str, event_id: str, *, forged: bool = False) -> dict:
    entity = {"id": PAYMENT, "entity": "payment", "order_id": ORDER, "amount": 49900}
    payload = {"entity": "event", "event": event, "payload": {"payment": {"entity": entity}}}
    body = json.dumps(payload)
    signature = "0" * 64 if forged else _sign("MERCHANT_WEBHOOK_SECRET", body.encode())
    return {
        "path": case.webhook,
        "body": body,
        "headers": {
            "content-type": "application/json",
            "x-razorpay-signature": signature,
            "x-razorpay-event-id": event_id,
        },
    }


def callback(case: Case, *, order_id: str = ORDER) -> dict:
    fields = {
        "razorpay_payment_id": PAYMENT,
        "razorpay_order_id": order_id,
        "razorpay_signature": _sign("MERCHANT_CHECKOUT_SECRET", f"{order_id}|{PAYMENT}".encode()),
    }
    if case.callback_format == "query":
        return {"path": case.callback, "params": fields, "headers": {}}
    headers = {"content-type": "application/json"}
    return {"path": case.callback, "body": json.dumps(fields), "headers": headers}


class Worker:
    def __init__(self, directory: Path) -> None:
        self.process = subprocess.Popen(
            [sys.executable, str(Path(__file__).with_name("oracle_worker.py"))],
            cwd=directory,
            env={**SECRETS, "PATH": os.environ["PATH"], "PYTHONDONTWRITEBYTECODE": "1"},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        assert self.read() == "ready", "the merchant did not start"

    def write(self, message: object) -> None:
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def read(self) -> object:
        line = self.process.stdout.readline()
        return json.loads(line) if line else None

    def ask(self, message: object) -> object:
        self.write(message)
        return self.read()

    def stop(self) -> None:
        self.process.stdin.close()
        self.process.wait(timeout=10)


def play(case: Case, history: tuple[str, ...], directory: Path) -> int:
    """Play one history against a fresh merchant and return what the customer received."""

    captured_event = "order.paid" if case.case_id == "receipts_order_paid" else "payment.captured"
    captured = webhook(case, captured_event, "evt_captured")
    worker = Worker(case.build(directory))
    try:
        for step in history:
            kind, _, detail = step.partition("@")
            if kind in {"captured", "duplicate", "redeliver"}:
                worker.ask({"send": captured})
            elif kind == "authorized":
                worker.ask({"send": webhook(case, "payment.authorized", "evt_authorized")})
            elif kind == "callback":
                worker.ask({"send": callback(case)})
            elif kind == "forged":
                worker.ask({"send": webhook(case, captured_event, "evt_forged", forged=True)})
            elif kind == "tampered":
                # A real signature, but for a cheaper order the attacker paid for.
                worker.ask({"send": callback(case, order_id="order_attacker")})
            elif kind == "restart":
                worker.stop()
                worker = Worker(directory)
            elif kind == "wait":
                worker.ask({"wait": 7200})
            elif kind == "crash":
                worker.ask({"kill_at": detail or case.target})
                assert worker.ask({"send": captured}) is None, "the crash point was not reached"
                worker.stop()
                worker = Worker(directory)
            elif kind == "overlap":
                _overlap(worker, captured, case, directory)
            else:
                raise ValueError(f"unknown step {step}")
        worker.stop()
        worker = Worker(directory)
        return int(worker.ask({"count": case.counter, "payment_id": PAYMENT}))
    finally:
        if worker.process.poll() is None:
            worker.process.kill()
        worker.process.wait()


def _overlap(first: Worker, request: dict, case: Case, directory: Path) -> None:
    """Send the duplicate to a second worker while the first is inside fulfilment."""

    second = Worker(directory)
    first.ask({"hold_at": case.target})
    assert first.ask({"send": request}) == "held", "the hold point was not reached"
    duplicate = threading.Thread(target=second.ask, args=({"send": request},))
    duplicate.start()
    duplicate.join(OVERLAP_GRACE_SECONDS)
    first.write("release")
    first.read()
    duplicate.join()
    second.stop()


def deliveries(history: tuple[str, ...]) -> int:
    cost = {"overlap": 2, "restart": 0, "wait": 0}
    return sum(cost.get(step, 1) for step in history)


def _possible(case: Case, history: tuple[str, ...]) -> bool:
    if case.callback is None and CALLBACK_STEPS & set(history):
        return False
    return case.workers == "MULTIPLE_WORKERS" or "overlap" not in history


def check(case: Case) -> list[str]:
    problems = []

    def delivered(history: tuple[str, ...]) -> int:
        with tempfile.TemporaryDirectory() as temporary:
            return play(case, history, Path(temporary) / "merchant")

    if case.kind == "BUG":
        count = delivered(case.witness)
        expected = {"DUPLICATE": count > 1, "LOST": count == 0, "FORGED": count > 0}
        if not expected[case.violation]:
            problems.append(f"{' > '.join(case.witness)} delivered {count}")
        if case.violation != "FORGED":
            for history in HISTORIES:
                if deliveries(history) < case.deliveries and _possible(case, history):
                    count = delivered(history)
                    if count != 1:
                        problems.append(f"{' > '.join(history)} is shorter and delivered {count}")
        return problems
    for history, due in [*((h, 1) for h in HISTORIES), *((h, 0) for h in NOTHING_DUE)]:
        if not _possible(case, history):
            continue
        count = delivered(history)
        if count != due:
            problems.append(f"{' > '.join(history)} delivered {count}, expected {due}")
    return problems


def main() -> int:
    cases = load_cases()
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(check, cases))
    for case, problems in zip(cases, results, strict=True):
        print(f"{'ok  ' if not problems else 'BAD '} {case.case_id}")
        for problem in problems:
            print(f"       {problem}")
    return int(any(results))


if __name__ == "__main__":
    sys.exit(main())
