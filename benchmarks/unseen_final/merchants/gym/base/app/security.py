import hashlib
import hmac
import os

from fastapi import HTTPException, Request


def sign(secret_name: str, message: bytes) -> str:
    return hmac.new(os.environ[secret_name].encode(), message, hashlib.sha256).hexdigest()


async def checked_event(request: Request) -> dict:
    expected = sign("MERCHANT_WEBHOOK_SECRET", await request.body())
    if not hmac.compare_digest(expected, request.headers.get("x-razorpay-signature", "")):
        raise HTTPException(status_code=400)
    return await request.json()


async def checked_callback(request: Request) -> dict:
    fields = await request.json()
    order_id = os.environ["MERCHANT_SERVER_ORDER_ID"]
    message = f"{order_id}|{fields['razorpay_payment_id']}".encode()
    expected = sign("MERCHANT_CHECKOUT_SECRET", message)
    if fields["razorpay_order_id"] != order_id:
        raise HTTPException(status_code=400)
    if not hmac.compare_digest(expected, fields["razorpay_signature"]):
        raise HTTPException(status_code=400)
    return fields
