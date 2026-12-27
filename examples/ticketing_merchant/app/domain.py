"""Ticketing-domain actions with deliberately plausible semantic names."""

from __future__ import annotations

import sqlite3

from .storage import count_admission_passes, record_admission_pass, record_roster_binding


def bind_attendee_roster_row(
    payment_id: str, connection: sqlite3.Connection | None = None
) -> dict[str, str | int]:
    """Bind paid attendee metadata into the event roster."""

    row_id = record_roster_binding(payment_id, connection)
    return {"payment_id": payment_id, "roster_row_id": row_id}


def mint_admission_pass(
    payment_id: str, connection: sqlite3.Connection | None = None
) -> dict[str, str | int]:
    """Create the scan-ready admission entitlement purchased by the attendee."""

    pass_id = record_admission_pass(payment_id, connection)
    return {"payment_id": payment_id, "admission_pass_id": pass_id}


def admission_passes_for(payment_id: str) -> int:
    """How many passes this payment has really produced. Usable as an effect probe."""

    return count_admission_passes(payment_id)
