import os

import razorpay
from fastapi import FastAPI, HTTPException, Request

from .store import connect, record_donation

app = FastAPI()
client = razorpay.Client(auth=("rzp_test_key", "unused"))


def send_receipt_email(payment_id):
    raise RuntimeError(f"mail server refused the receipt for {payment_id}")


@app.post("/donations/webhook")
async def donation_webhook(request: Request):
    raw_body = await request.body()
    signature = request.headers["x-razorpay-signature"]
    try:
        client.utility.verify_webhook_signature(
            raw_body, signature, os.environ["MERCHANT_WEBHOOK_SECRET"]
        )
    except razorpay.SignatureVerificationError:
        raise HTTPException(status_code=400) from None
    payload = await request.json()
    if payload["event"] != "payment.captured":
        return {"ok": True}
    event_id = request.headers["x-razorpay-event-id"]
    payment_id = payload["payload"]["payment"]["entity"]["id"]
    db = connect()
    if db.execute("SELECT 1 FROM handled WHERE event_id = ?", (event_id,)).fetchone():
        return {"ok": True, "duplicate": True}
    record_donation(payment_id, db)
    send_receipt_email(payment_id)
    db.execute("INSERT INTO handled VALUES (?)", (event_id,))
    return {"ok": True}
