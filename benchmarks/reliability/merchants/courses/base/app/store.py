import sqlite3
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "data" / "courses.sqlite3"
DATABASE.parent.mkdir(exist_ok=True)


def connect():
    return sqlite3.connect(DATABASE, timeout=5, isolation_level=None)


def remember(table, key, db):
    """True the first time a key is seen."""

    return db.execute(f"INSERT OR IGNORE INTO {table} VALUES (?)", (key,)).rowcount == 1


def access_count(payment_id):
    db = connect()
    try:
        query = "SELECT COUNT(*) FROM access WHERE payment_id = ?"
        return db.execute(query, (payment_id,)).fetchone()[0]
    finally:
        db.close()


setup = connect()
setup.execute("CREATE TABLE IF NOT EXISTS payments (payment_id TEXT PRIMARY KEY)")
setup.execute("CREATE TABLE IF NOT EXISTS events (event_id TEXT PRIMARY KEY)")
setup.execute("CREATE TABLE IF NOT EXISTS access (id INTEGER PRIMARY KEY, payment_id TEXT)")
setup.close()
