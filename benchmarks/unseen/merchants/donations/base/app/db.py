import sqlite3
from contextlib import contextmanager
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "data" / "donations.sqlite3"
DATABASE.parent.mkdir(exist_ok=True)


@contextmanager
def open_database():
    """One write transaction at a time. Leaving without an error commits it."""

    db = sqlite3.connect(DATABASE, timeout=5, isolation_level=None)
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.execute("COMMIT")
    finally:
        db.close()


with open_database() as setup:
    setup.execute("CREATE TABLE IF NOT EXISTS credits (id INTEGER PRIMARY KEY, payment_id TEXT)")
    setup.execute("CREATE TABLE IF NOT EXISTS seen (key TEXT PRIMARY KEY)")
