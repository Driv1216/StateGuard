import hashlib
import hmac
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .delivery import deliver_license

app = FastAPI()


def is_authentic(secret, message, signature):
    digest = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(digest, signature)


@app.post("/razorpay-webhook")
async def razorpay_webhook(request: Request):
    raw_body = await request.body()
    signature = request.headers["x-razorpay-signature"]
    if not is_authentic(os.environ["MERCHANT_WEBHOOK_SECRET"], raw_body, signature):
        return JSONResponse({"error": "bad signature"}, status_code=400)
    payload = await request.json()
    payment_id = payload["payload"]["payment"]["entity"]["id"]
    if payload["event"] == "payment.captured":
        deliver_license(payment_id)
    return JSONResponse({"ok": True})


@app.post("/purchase/return")
async def purchase_return(request: Request):
    payload = await request.json()
    payment_id = payload["razorpay_payment_id"]
    order_id = os.environ["MERCHANT_SERVER_ORDER_ID"]
    message = f"{order_id}|{payment_id}".encode()
    signature = payload["razorpay_signature"]
    if payload["razorpay_order_id"] != order_id:
        return JSONResponse({"error": "unknown order"}, status_code=400)
    if not is_authentic(os.environ["MERCHANT_CHECKOUT_SECRET"], message, signature):
        return JSONResponse({"error": "bad signature"}, status_code=400)
    deliver_license(payment_id)
    return JSONResponse({"ok": True})
