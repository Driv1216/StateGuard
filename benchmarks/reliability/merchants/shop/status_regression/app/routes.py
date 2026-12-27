import os

import razorpay
from fastapi import APIRouter, HTTPException, Request

from .fulfilment import ship_order
from .orders import mark_paid, order_lock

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
    if event["event"] == "payment.captured":
        with order_lock(payment["order_id"]) as db:
            if mark_paid(payment["order_id"], db):
                ship_order(payment["id"], db)
    elif event["event"] == "payment.authorized":
        with order_lock(payment["order_id"]) as db:
            query = "UPDATE orders SET status = 'authorized' WHERE order_id = ?"
            db.execute(query, (payment["order_id"],))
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
    with order_lock(order_id) as db:
        if mark_paid(order_id, db):
            ship_order(payment_id, db)
    return {"ok": True}


api.include_router(payments)
