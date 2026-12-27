import sqlite3
import time
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "data" / "licenses.sqlite3"
DATABASE.parent.mkdir(exist_ok=True)


def connect():
    return sqlite3.connect(DATABASE, timeout=5, isolation_level=None)


def generate_license(payment_id, db):
    """Create the license key the customer bought."""

    query = "INSERT INTO licenses(payment_id, created_at) VALUES (?, ?)"
    db.execute(query, (payment_id, time.time()))
    return payment_id


def licenses_for(payment_id):
    db = connect()
    try:
        query = "SELECT COUNT(*) FROM licenses WHERE payment_id = ?"
        return db.execute(query, (payment_id,)).fetchone()[0]
    finally:
        db.close()


setup = connect()
setup.execute(
    "CREATE TABLE IF NOT EXISTS licenses (id INTEGER PRIMARY KEY, payment_id TEXT, created_at REAL)"
)
setup.close()
