import asyncio
import sqlite3
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "data" / "courier.sqlite3"
DATABASE.parent.mkdir(exist_ok=True)
fulfilment_lock = asyncio.Lock()


def connect():
    return sqlite3.connect(DATABASE, timeout=5, isolation_level=None)


async def dispatch_parcel(db, payment_id):
    """Send the courier for this order."""

    db.execute("INSERT INTO parcels(payment_id) VALUES (?)", (payment_id,))


async def fulfil(payment_id):
    async with fulfilment_lock:
        if parcels_for(payment_id):
            return
        db = connect()
        try:
            await dispatch_parcel(db, payment_id)
        finally:
            db.close()


def parcels_for(payment_id):
    db = connect()
    try:
        query = "SELECT COUNT(*) FROM parcels WHERE payment_id = ?"
        return db.execute(query, (payment_id,)).fetchone()[0]
    finally:
        db.close()


setup = connect()
setup.execute("CREATE TABLE IF NOT EXISTS fulfilled (payment_id TEXT PRIMARY KEY)")
setup.execute("CREATE TABLE IF NOT EXISTS parcels (id INTEGER PRIMARY KEY, payment_id TEXT)")
setup.close()
