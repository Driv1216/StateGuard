import os
from hashlib import sha256
from hmac import compare_digest, new

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .campaign import credit_once

app = FastAPI()


def digest(secret_name, message):
    return new(os.environ[secret_name].encode(), message, sha256).hexdigest()


@app.post("/razorpay/events")
async def razorpay_events(request: Request):
    body = await request.body()
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not compare_digest(digest("MERCHANT_WEBHOOK_SECRET", body), signature):
        return JSONResponse({"detail": "bad signature"}, status_code=403)
    payload = await request.json()
    match payload.get("event"):
        case "payment.captured":
            payment = payload["payload"]["payment"]["entity"]
            credit_once(payment["id"], key=request.headers["X-Razorpay-Event-Id"])
        case _:
            pass
    return {"received": True}


@app.post("/thank-you")
async def thank_you(request: Request):
    payload = await request.json()
    payment_id = payload.get("razorpay_payment_id")
    order_id = payload.get("razorpay_order_id")
    signature = payload.get("razorpay_signature")
    if order_id != os.environ["MERCHANT_SERVER_ORDER_ID"]:
        return JSONResponse({"detail": "unknown order"}, status_code=400)
    message = f"{order_id}|{payment_id}".encode()
    if not compare_digest(digest("MERCHANT_CHECKOUT_SECRET", message), signature):
        return JSONResponse({"detail": "bad signature"}, status_code=400)
    credit_once(payment_id)
    return {"thanks": True}
