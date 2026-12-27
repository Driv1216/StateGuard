from .store import add_ticket


def issue_ticket(payment_id, db):
    """Give the buyer an entry ticket."""

    add_ticket(payment_id, db)
    return payment_id
