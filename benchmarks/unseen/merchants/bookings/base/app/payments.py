import hashlib
import hmac
import json
import os

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel

from .service import BookingService

router = APIRouter(prefix="/payments", tags=["payments"])
bookings = BookingService()


class PaymentConfirmation(BaseModel):
    razorpay_payment_id: str
    razorpay_order_id: str
    razorpay_signature: str


def check_signature(secret: str, message: bytes, signature: str) -> None:
    digest = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(digest, signature):
        raise HTTPException(status_code=400, detail="invalid signature")


@router.post("/webhook")
async def handle_webhook(request: Request, x_razorpay_signature: str = Header()):
    body = await request.body()
    check_signature(os.environ["MERCHANT_WEBHOOK_SECRET"], body, x_razorpay_signature)
    event = json.loads(body)
    if event["event"] == "payment.captured":
        bookings.confirm(event["payload"]["payment"]["entity"]["id"])
    return {"status": "ok"}


@router.post("/confirm")
def confirm_booking(confirmation: PaymentConfirmation):
    order_id = os.environ["MERCHANT_SERVER_ORDER_ID"]
    if confirmation.razorpay_order_id != order_id:
        raise HTTPException(status_code=400, detail="unknown order")
    message = f"{order_id}|{confirmation.razorpay_payment_id}".encode()
    secret = os.environ["MERCHANT_CHECKOUT_SECRET"]
    check_signature(secret, message, confirmation.razorpay_signature)
    bookings.confirm(confirmation.razorpay_payment_id)
    return {"status": "confirmed"}
