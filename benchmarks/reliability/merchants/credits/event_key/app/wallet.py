from .ledger import add_entry


def credit_wallet(payment_id, key):
    """Add the purchased credits once for each idempotency key."""

    add_entry(payment_id, key=key)
    return payment_id
