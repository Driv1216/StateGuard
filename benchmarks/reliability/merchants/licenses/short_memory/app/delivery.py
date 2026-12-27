import time

from .keys import connect, generate_license

REMEMBER_SECONDS = 60 * 60


def deliver_license(payment_id):
    """Skip payments delivered in the last hour."""

    db = connect()
    db.execute("BEGIN IMMEDIATE")
    query = "SELECT MAX(created_at) FROM licenses WHERE payment_id = ?"
    last = db.execute(query, (payment_id,)).fetchone()[0]
    if last is None or time.time() - last > REMEMBER_SECONDS:
        generate_license(payment_id, db)
    db.execute("COMMIT")
    db.close()
