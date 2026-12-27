from .keys import connect, generate_license

delivered = set()


def deliver_license(payment_id):
    if payment_id in delivered:
        return
    db = connect()
    generate_license(payment_id, db)
    db.close()
    delivered.add(payment_id)
