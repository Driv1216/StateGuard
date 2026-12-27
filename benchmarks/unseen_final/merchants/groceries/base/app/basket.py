import sqlite3
from contextlib import contextmanager
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "data" / "groceries.sqlite3"
DATABASE.parent.mkdir(exist_ok=True)


class Order:
    def __init__(self, db, order_id):
        self.db = db
        self.order_id = order_id

    def claim(self, mark):
        query = "INSERT OR IGNORE INTO marks VALUES (?, ?)"
        return self.db.execute(query, (self.order_id, mark)).rowcount == 1

    def note(self, mark):
        self.claim(mark)


@contextmanager
def open_order(order_id):
    db = sqlite3.connect(DATABASE, timeout=5, isolation_level=None)
    try:
        db.execute("BEGIN IMMEDIATE")
        yield Order(db, order_id)
        db.execute("COMMIT")
    finally:
        db.close()


def deliver_basket(order, payment_id):
    """Send the groceries."""

    order.db.execute("INSERT INTO baskets(payment_id) VALUES (?)", (payment_id,))


def baskets_for(payment_id):
    db = sqlite3.connect(DATABASE, timeout=5)
    try:
        query = "SELECT COUNT(*) FROM baskets WHERE payment_id = ?"
        return db.execute(query, (payment_id,)).fetchone()[0]
    finally:
        db.close()


with sqlite3.connect(DATABASE, timeout=5) as setup:
    setup.execute(
        "CREATE TABLE IF NOT EXISTS marks (order_id TEXT, mark TEXT, PRIMARY KEY (order_id, mark))"
    )
    setup.execute("CREATE TABLE IF NOT EXISTS baskets (id INTEGER PRIMARY KEY, payment_id TEXT)")
