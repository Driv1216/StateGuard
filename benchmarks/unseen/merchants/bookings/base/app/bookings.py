import sqlite3
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "data" / "bookings.sqlite3"
DATABASE.parent.mkdir(exist_ok=True)


def connect():
    return sqlite3.connect(DATABASE, timeout=5, isolation_level=None)


def mark_confirmed(db, payment_id):
    cursor = db.execute("INSERT OR IGNORE INTO confirmed VALUES (?)", (payment_id,))
    return cursor.rowcount == 1


def reserve_seat(db, payment_id):
    """Hold the seat the customer paid for."""

    db.execute("INSERT INTO seats(payment_id) VALUES (?)", (payment_id,))


def seats_for(payment_id):
    db = connect()
    try:
        query = "SELECT COUNT(*) FROM seats WHERE payment_id = ?"
        return db.execute(query, (payment_id,)).fetchone()[0]
    finally:
        db.close()


setup = connect()
setup.execute("CREATE TABLE IF NOT EXISTS confirmed (payment_id TEXT PRIMARY KEY)")
setup.execute("CREATE TABLE IF NOT EXISTS seats (id INTEGER PRIMARY KEY, payment_id TEXT)")
setup.close()
