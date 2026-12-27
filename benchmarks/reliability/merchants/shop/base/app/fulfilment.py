def ship_order(payment_id, db):
    """Send the parcel the customer paid for."""

    db.execute("INSERT INTO shipments(payment_id) VALUES (?)", (payment_id,))
    return payment_id
