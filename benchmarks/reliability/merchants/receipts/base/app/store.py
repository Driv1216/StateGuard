import sqlite3
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "data" / "receipts.sqlite3"
DATABASE.parent.mkdir(exist_ok=True)


def connect():
    return sqlite3.connect(DATABASE, timeout=5, isolation_level=None)


def record_donation(payment_id, db):
    """Count the donation towards the campaign and issue its receipt."""

    db.execute("INSERT INTO donations(payment_id) VALUES (?)", (payment_id,))
    return payment_id


def donations_for(payment_id):
    db = connect()
    try:
        query = "SELECT COUNT(*) FROM donations WHERE payment_id = ?"
        return db.execute(query, (payment_id,)).fetchone()[0]
    finally:
        db.close()


setup = connect()
setup.execute("CREATE TABLE IF NOT EXISTS handled (event_id TEXT PRIMARY KEY)")
setup.execute("CREATE TABLE IF NOT EXISTS donations (id INTEGER PRIMARY KEY, payment_id TEXT)")
setup.close()
