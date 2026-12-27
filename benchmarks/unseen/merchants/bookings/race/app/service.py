from .bookings import connect, reserve_seat, seats_for


class BookingService:
    def confirm(self, payment_id: str) -> None:
        if seats_for(payment_id):
            return
        db = connect()
        try:
            reserve_seat(db, payment_id)
        finally:
            db.close()
