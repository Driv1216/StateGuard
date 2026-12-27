import hashlib
import hmac
import os

from fastapi import Depends, FastAPI, HTTPException, Request

from .wallet import credit_wallet

app = FastAPI()


def server_order_id():
    return os.environ["MERCHANT_SERVER_ORDER_ID"]


@app.post("/hooks/razorpay", status_code=202)
async def razorpay_hook(request: Request):
    raw = await request.body()
    received = request.headers["x-razorpay-signature"]
    secret = os.environ["MERCHANT_WEBHOOK_SECRET"].encode()
    expected = hmac.new(secret, raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        raise HTTPException(status_code=401)
    data = await request.json()
    if data["event"] != "payment.captured":
        return {"ignored": True}
    payment_id = data["payload"]["payment"]["entity"]["id"]
    credit_wallet(payment_id, key=request.headers["x-razorpay-event-id"])
    return {"credited": True}


@app.post("/wallet/top-up/complete")
async def top_up_complete(request: Request, expected_order: str = Depends(server_order_id)):
    data = await request.json()
    payment_id = data["razorpay_payment_id"]
    if data["razorpay_order_id"] != expected_order:
        raise HTTPException(status_code=400)
    secret = os.environ["MERCHANT_CHECKOUT_SECRET"].encode()
    message = f"{expected_order}|{payment_id}".encode()
    expected = hmac.new(secret, message, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, data["razorpay_signature"]):
        raise HTTPException(status_code=400)
    credit_wallet(payment_id, key=payment_id)
    return {"credited": True}
