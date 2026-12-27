from .db import open_database


def credit_campaign(db, payment_id):
    """Add the donation to the campaign total."""

    db.execute("INSERT INTO credits(payment_id) VALUES (?)", (payment_id,))


def credit_once(payment_id, key=None):
    with open_database() as db:
        fresh = db.execute("INSERT OR IGNORE INTO seen VALUES (?)", (key or payment_id,))
        if fresh.rowcount:
            credit_campaign(db, payment_id)


def credits_for(payment_id):
    with open_database() as db:
        query = "SELECT COUNT(*) FROM credits WHERE payment_id = ?"
        return db.execute(query, (payment_id,)).fetchone()[0]
