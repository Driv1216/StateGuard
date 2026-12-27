from .ledger import add_entry


def credit_wallet(payment_id):
    """Add the purchased credits. Calling it again for the same payment changes nothing."""

    add_entry(payment_id, key=payment_id)
    return payment_id
