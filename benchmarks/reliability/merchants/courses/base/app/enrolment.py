from .store import connect, remember


def unlock_course(payment_id, db):
    """Give the student access to the course."""

    db.execute("INSERT INTO access(payment_id) VALUES (?)", (payment_id,))
    return payment_id


def enrol_once(payment_id):
    db = connect()
    try:
        db.execute("BEGIN IMMEDIATE")
        if remember("payments", payment_id, db):
            unlock_course(payment_id, db)
        db.execute("COMMIT")
    finally:
        db.close()
