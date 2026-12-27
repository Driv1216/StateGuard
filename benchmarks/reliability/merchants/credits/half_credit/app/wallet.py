from .ledger import add_entry, connect


def credit_wallet(payment_id):
    """Add the purchased credits, unless an earlier call reserved this payment."""

    db = connect()
    query = "INSERT OR IGNORE INTO reservations VALUES (?)"
    is_new = db.execute(query, (payment_id,)).rowcount == 1
    db.close()
    if is_new:
        add_entry(payment_id, key=payment_id)
    return payment_id
