import hashlib
import hmac
import os

from fastapi import FastAPI, HTTPException, Request

from .domain import issue_ticket
from .store import claim, transaction

app = FastAPI()


def signature_for(secret_name, message):
    return hmac.new(os.environ[secret_name].encode(), message, hashlib.sha256).hexdigest()


@app.post("/webhooks/razorpay")
async def razorpay_webhook(request: Request):
    raw_body = await request.body()
    signature = request.headers["x-razorpay-signature"]
    if not hmac.compare_digest(signature_for("MERCHANT_WEBHOOK_SECRET", raw_body), signature):
        raise HTTPException(status_code=400)
    payload = await request.json()
    payment_id = payload["payload"]["payment"]["entity"]["id"]
    if payload["event"] == "payment.captured":
        with transaction() as db:
            is_new = claim(payment_id, db)
        if is_new:
            with transaction() as db:
                issue_ticket(payment_id, db)
    return {"ok": True}


@app.post("/checkout/complete")
async def checkout_complete(request: Request):
    payload = await request.json()
    payment_id = payload["razorpay_payment_id"]
    server_order_id = os.environ["MERCHANT_SERVER_ORDER_ID"]
    if payload["razorpay_order_id"] != server_order_id:
        raise HTTPException(status_code=400)
    message = f"{server_order_id}|{payment_id}".encode()
    expected = signature_for("MERCHANT_CHECKOUT_SECRET", message)
    if not hmac.compare_digest(expected, payload["razorpay_signature"]):
        raise HTTPException(status_code=400)
    with transaction() as db:
        is_new = claim(payment_id, db)
    if is_new:
        with transaction() as db:
            issue_ticket(payment_id, db)
    return {"ok": True}
