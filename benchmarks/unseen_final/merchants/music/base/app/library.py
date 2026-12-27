import sqlite3
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "data" / "music.sqlite3"
DATABASE.parent.mkdir(exist_ok=True)


def connect():
    return sqlite3.connect(DATABASE, timeout=5, isolation_level=None)


def add_album(db, payment_id):
    """Put the album in the customer's library."""

    db.execute("INSERT INTO albums(payment_id) VALUES (?)", (payment_id,))


def add_album_once(payment_id):
    db = connect()
    db.execute("BEGIN IMMEDIATE")
    if not db.execute("SELECT 1 FROM albums WHERE payment_id = ?", (payment_id,)).fetchone():
        add_album(db, payment_id)
    db.execute("COMMIT")
    db.close()


def albums_for(payment_id):
    db = connect()
    query = "SELECT COUNT(*) FROM albums WHERE payment_id = ?"
    count = db.execute(query, (payment_id,)).fetchone()[0]
    db.close()
    return count


setup = connect()
setup.execute("CREATE TABLE IF NOT EXISTS albums (id INTEGER PRIMARY KEY, payment_id TEXT)")
setup.close()
