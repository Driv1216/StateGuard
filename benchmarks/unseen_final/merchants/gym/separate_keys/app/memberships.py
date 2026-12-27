import sqlite3
from contextlib import closing
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "data" / "gym.sqlite3"
DATABASE.parent.mkdir(exist_ok=True)


def connect() -> sqlite3.Connection:
    return sqlite3.connect(DATABASE, timeout=5, isolation_level=None)


def start_membership(db: sqlite3.Connection, payment_id: str) -> None:
    """Open the gym doors for this customer."""

    db.execute("INSERT INTO memberships(payment_id) VALUES (?)", (payment_id,))


def activate_once(payment_id: str, key: str | None = None) -> None:
    with closing(connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        claimed = db.execute(
            "INSERT OR IGNORE INTO payments VALUES (?, 'new')", (key or payment_id,)
        )
        if claimed.rowcount:
            start_membership(db, payment_id)
        db.execute("COMMIT")


def memberships_for(payment_id: str) -> int:
    with closing(connect()) as db:
        query = "SELECT COUNT(*) FROM memberships WHERE payment_id = ?"
        return db.execute(query, (payment_id,)).fetchone()[0]


with closing(connect()) as setup:
    setup.execute("CREATE TABLE IF NOT EXISTS payments (id TEXT PRIMARY KEY, state TEXT)")
    setup.execute(
        "CREATE TABLE IF NOT EXISTS memberships (id INTEGER PRIMARY KEY, payment_id TEXT)"
    )
