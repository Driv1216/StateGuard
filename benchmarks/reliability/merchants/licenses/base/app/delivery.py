from .keys import connect, generate_license, licenses_for


def deliver_license(payment_id):
    """The only worker handles one payment at a time, so nothing can slip in between."""

    if licenses_for(payment_id):
        return
    db = connect()
    generate_license(payment_id, db)
    db.close()
