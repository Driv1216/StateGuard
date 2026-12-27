import sqlite3
from contextlib import contextmanager
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "data" / "shop.sqlite3"
DATABASE.parent.mkdir(exist_ok=True)


@contextmanager
def order_lock(order_id):
    """Open the order for writing. Other workers wait until this one is finished."""

    db = sqlite3.connect(DATABASE, timeout=5, isolation_level=None)
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT OR IGNORE INTO orders(order_id, status) VALUES (?, 'created')", (order_id,)
        )
        yield db
        db.execute("COMMIT")
    finally:
        db.close()


def mark_paid(order_id, db):
    """True only for the change that moved the order to paid."""

    query = "UPDATE orders SET status = 'paid' WHERE order_id = ? AND status != 'paid'"
    return db.execute(query, (order_id,)).rowcount == 1


def mark_authorized(order_id, db):
    query = "UPDATE orders SET status = 'authorized' WHERE order_id = ? AND status = 'created'"
    db.execute(query, (order_id,))


def shipments_for(payment_id):
    db = sqlite3.connect(DATABASE, timeout=5)
    try:
        query = "SELECT COUNT(*) FROM shipments WHERE payment_id = ?"
        return db.execute(query, (payment_id,)).fetchone()[0]
    finally:
        db.close()


with sqlite3.connect(DATABASE, timeout=5) as setup:
    setup.execute(
        "CREATE TABLE IF NOT EXISTS orders "
        "(order_id TEXT PRIMARY KEY, status TEXT, last_event_id TEXT)"
    )
    setup.execute("CREATE TABLE IF NOT EXISTS shipments (id INTEGER PRIMARY KEY, payment_id TEXT)")
