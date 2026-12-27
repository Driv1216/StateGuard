import os

import razorpay
from fastapi import FastAPI, HTTPException, Request

from .enrolment import enrol_once
from .store import connect, remember

app = FastAPI()
client = razorpay.Client(auth=("rzp_test_key", os.environ["MERCHANT_CHECKOUT_SECRET"]))


@app.post("/api/payments/webhook")
async def payment_webhook(request: Request):
    body = await request.body()
    signature = request.headers["x-razorpay-signature"]
    try:
        client.utility.verify_webhook_signature(
            body, signature, os.environ["MERCHANT_WEBHOOK_SECRET"]
        )
    except razorpay.SignatureVerificationError as error:
        raise HTTPException(status_code=400) from error
    payload = await request.json()
    payment_id = payload["payload"]["payment"]["entity"]["id"]
    if payload["event"] == "payment.captured":
        enrol_once(payment_id)
    return {"received": True}


@app.post("/api/payments/confirm")
def confirm_payment(razorpay_payment_id: str, razorpay_order_id: str, razorpay_signature: str):
    server_order_id = os.environ["MERCHANT_SERVER_ORDER_ID"]
    if razorpay_order_id != server_order_id:
        raise HTTPException(status_code=400)
    try:
        client.utility.verify_payment_signature(
            {
                "razorpay_order_id": server_order_id,
                "razorpay_payment_id": razorpay_payment_id,
                "razorpay_signature": razorpay_signature,
            }
        )
    except razorpay.SignatureVerificationError as error:
        raise HTTPException(status_code=400) from error
    # The webhook will unlock the course.
    db = connect()
    remember("payments", razorpay_payment_id, db)
    db.close()
    return {"enrolled": True}
