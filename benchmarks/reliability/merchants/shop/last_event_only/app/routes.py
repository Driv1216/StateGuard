import os

import razorpay
from fastapi import APIRouter, HTTPException, Request

from .fulfilment import ship_order
from .orders import mark_authorized, order_lock

api = APIRouter(prefix="/shop")
payments = APIRouter(prefix="/payments")
client = razorpay.Client(auth=("rzp_test_key", os.environ["MERCHANT_CHECKOUT_SECRET"]))


@payments.post("/webhook")
async def webhook(request: Request):
    body = await request.body()
    signature = request.headers["x-razorpay-signature"]
    try:
        client.utility.verify_webhook_signature(
            body, signature, os.environ["MERCHANT_WEBHOOK_SECRET"]
        )
    except razorpay.SignatureVerificationError as error:
        raise HTTPException(status_code=400) from error
    event = await request.json()
    payment = event["payload"]["payment"]["entity"]
    event_id = request.headers["x-razorpay-event-id"]
    with order_lock(payment["order_id"]) as db:
        query = "SELECT last_event_id FROM orders WHERE order_id = ?"
        last_event_id = db.execute(query, (payment["order_id"],)).fetchone()[0]
        if event_id == last_event_id:
            return {"ok": True, "duplicate": True}
        if event["event"] == "payment.captured":
            ship_order(payment["id"], db)
        elif event["event"] == "payment.authorized":
            mark_authorized(payment["order_id"], db)
        query = "UPDATE orders SET last_event_id = ? WHERE order_id = ?"
        db.execute(query, (event_id, payment["order_id"]))
    return {"ok": True}


@payments.post("/callback")
async def callback(request: Request):
    form = await request.json()
    payment_id = form["razorpay_payment_id"]
    order_id = os.environ["MERCHANT_SERVER_ORDER_ID"]
    if form["razorpay_order_id"] != order_id:
        raise HTTPException(status_code=400)
    try:
        client.utility.verify_payment_signature(
            {
                "razorpay_order_id": order_id,
                "razorpay_payment_id": payment_id,
                "razorpay_signature": form["razorpay_signature"],
            }
        )
    except razorpay.SignatureVerificationError as error:
        raise HTTPException(status_code=400) from error
    # The webhook ships the order. The browser only needs to know the payment is real.
    return {"ok": True}


api.include_router(payments)
