from .db import open_database


def credit_campaign(db, payment_id):
    """Add the donation to the campaign total."""

    db.execute("INSERT INTO credits(payment_id) VALUES (?)", (payment_id,))


def credit_once(payment_id):
    with open_database() as db:
        seen = db.execute("SELECT 1 FROM credits WHERE payment_id = ?", (payment_id,)).fetchone()
        if seen is None:
            credit_campaign(db, payment_id)


def credits_for(payment_id):
    with open_database() as db:
        query = "SELECT COUNT(*) FROM credits WHERE payment_id = ?"
        return db.execute(query, (payment_id,)).fetchone()[0]
