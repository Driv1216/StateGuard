"""Small SQLite persistence boundary for the ticketing example."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_DEMO_DIRECTORY = Path(__file__).resolve().parents[1] / ".demo"
_DATABASE_PATH = _DEMO_DIRECTORY / "merchant.sqlite3"


def _connect() -> sqlite3.Connection:
    _DEMO_DIRECTORY.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(_DATABASE_PATH, timeout=5.0)


def _initialize_database() -> None:
    with _connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS processed_webhook_events (
                event_id TEXT PRIMARY KEY
            );
            CREATE TABLE IF NOT EXISTS fulfilled_payments (
                payment_id TEXT PRIMARY KEY
            );
            CREATE TABLE IF NOT EXISTS attendee_roster (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                payment_id TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS admission_passes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                payment_id TEXT NOT NULL
            );
            """
        )


def claim_webhook_event(event_id: str) -> bool:
    """Atomically claim one provider event in the demo's persistent store."""

    with _connect() as connection:
        cursor = connection.execute(
            "INSERT OR IGNORE INTO processed_webhook_events(event_id) VALUES (?)",
            (event_id,),
        )
        return cursor.rowcount == 1


@contextmanager
def fulfil_payment_once(payment_id: str) -> Iterator[sqlite3.Connection | None]:
    """Claim one payment and do its work in the same transaction.

    Yields the open transaction to the first caller and ``None`` to any later one. If
    the process dies before the commit, the claim disappears together with the work, so
    a redelivered event can start again. A concurrent caller waits for the first one.
    """

    connection = sqlite3.connect(_DATABASE_PATH, timeout=5.0, isolation_level=None)
    try:
        connection.execute("BEGIN IMMEDIATE")
        claimed = connection.execute(
            "INSERT OR IGNORE INTO fulfilled_payments(payment_id) VALUES (?)", (payment_id,)
        )
        yield connection if claimed.rowcount == 1 else None
        connection.execute("COMMIT")
    finally:
        # Closing without a commit rolls everything back.
        connection.close()


def _insert(statement: str, payment_id: str, connection: sqlite3.Connection | None) -> int:
    if connection is not None:
        return int(connection.execute(statement, (payment_id,)).lastrowid or 0)
    with _connect() as own_connection:
        return int(own_connection.execute(statement, (payment_id,)).lastrowid or 0)


def record_roster_binding(payment_id: str, connection: sqlite3.Connection | None = None) -> int:
    return _insert("INSERT INTO attendee_roster(payment_id) VALUES (?)", payment_id, connection)


def record_admission_pass(payment_id: str, connection: sqlite3.Connection | None = None) -> int:
    return _insert("INSERT INTO admission_passes(payment_id) VALUES (?)", payment_id, connection)


def count_admission_passes(payment_id: str) -> int:
    with _connect() as connection:
        row = connection.execute(
            "SELECT COUNT(*) FROM admission_passes WHERE payment_id = ?", (payment_id,)
        ).fetchone()
        return int(row[0])


_initialize_database()
