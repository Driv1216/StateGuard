from .bookings import connect, mark_confirmed, reserve_seat


class BookingService:
    def confirm(self, payment_id: str) -> None:
        db = connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            if mark_confirmed(db, payment_id):
                reserve_seat(db, payment_id)
            db.execute("COMMIT")
        finally:
            db.close()
