import sqlite3
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "data" / "exams.sqlite3"
DATABASE.parent.mkdir(exist_ok=True)


def connect():
    return sqlite3.connect(DATABASE, timeout=5, isolation_level=None)


def open_exam(db, payment_id):
    """Let the student sit the exam."""

    db.execute("INSERT INTO sittings(payment_id) VALUES (?)", (payment_id,))


class ExamService:
    def unlock(self, payment_id):
        db = connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO unlocked VALUES (?)", (payment_id,))
            db.execute("COMMIT")
            open_exam(db, payment_id)
        except sqlite3.IntegrityError:
            pass
        finally:
            db.close()


def sittings_for(payment_id):
    db = connect()
    try:
        query = "SELECT COUNT(*) FROM sittings WHERE payment_id = ?"
        return db.execute(query, (payment_id,)).fetchone()[0]
    finally:
        db.close()


exam_service = ExamService()
setup = connect()
setup.execute("CREATE TABLE IF NOT EXISTS unlocked (payment_id TEXT PRIMARY KEY)")
setup.execute("CREATE TABLE IF NOT EXISTS sittings (id INTEGER PRIMARY KEY, payment_id TEXT)")
setup.close()
