import sqlite3
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "data" / "credits.sqlite3"
DATABASE.parent.mkdir(exist_ok=True)


def connect():
    return sqlite3.connect(DATABASE, timeout=5, isolation_level=None)


def add_entry(payment_id, key):
    db = connect()
    try:
        db.execute("INSERT OR IGNORE INTO ledger VALUES (?, ?)", (key, payment_id))
    finally:
        db.close()


def credits_for(payment_id):
    """How many times this payment has been credited."""

    db = connect()
    try:
        query = "SELECT COUNT(*) FROM ledger WHERE payment_id = ?"
        return db.execute(query, (payment_id,)).fetchone()[0]
    finally:
        db.close()


setup = connect()
setup.execute("CREATE TABLE IF NOT EXISTS ledger (entry_key TEXT PRIMARY KEY, payment_id TEXT)")
setup.execute("CREATE TABLE IF NOT EXISTS reservations (payment_id TEXT PRIMARY KEY)")
setup.close()
