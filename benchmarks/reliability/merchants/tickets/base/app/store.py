import sqlite3
from contextlib import contextmanager
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "data" / "tickets.sqlite3"
DATABASE.parent.mkdir(exist_ok=True)


def connect():
    return sqlite3.connect(DATABASE, timeout=5, isolation_level=None)


@contextmanager
def transaction():
    db = connect()
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.execute("COMMIT")
    finally:
        db.close()


def claim(payment_id, db):
    row = db.execute("INSERT OR IGNORE INTO claims VALUES (?, 'started')", (payment_id,))
    return row.rowcount == 1


def claim_state(payment_id, db):
    row = db.execute("SELECT state FROM claims WHERE payment_id = ?", (payment_id,)).fetchone()
    return row[0] if row else None


def finish(payment_id, db):
    db.execute("UPDATE claims SET state = 'done' WHERE payment_id = ?", (payment_id,))


def add_ticket(payment_id, db):
    db.execute("INSERT INTO tickets(payment_id) VALUES (?)", (payment_id,))


def tickets_for(payment_id):
    db = connect()
    try:
        query = "SELECT COUNT(*) FROM tickets WHERE payment_id = ?"
        return db.execute(query, (payment_id,)).fetchone()[0]
    finally:
        db.close()


with transaction() as setup:
    setup.execute("CREATE TABLE IF NOT EXISTS claims (payment_id TEXT PRIMARY KEY, state TEXT)")
    setup.execute("CREATE TABLE IF NOT EXISTS tickets (id INTEGER PRIMARY KEY, payment_id TEXT)")
