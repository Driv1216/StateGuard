import hashlib
import hmac
import json
import os

from fastapi import FastAPI, Header, Request, Response

from .basket import deliver_basket, open_order

app = FastAPI()

CAPTURED = "payment.captured"
AUTHORIZED = "payment.authorized"


def signature(secret, message):
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


@app.post("/rzp")
async def rzp(request: Request, x_razorpay_signature: str = Header(...)):
    raw_body = await request.body()
    expected = signature(os.environ["MERCHANT_WEBHOOK_SECRET"], raw_body)
    if not hmac.compare_digest(expected, x_razorpay_signature):
        return Response(status_code=400)
    event = json.loads(raw_body)
    payment = event["payload"]["payment"]["entity"]
    if event["event"] == CAPTURED:
        with open_order(payment["order_id"]) as order:
            is_new = order.claim("delivered")
        if is_new:
            with open_order(payment["order_id"]) as order:
                deliver_basket(order, payment["id"])
    elif event["event"] == AUTHORIZED:
        with open_order(payment["order_id"]) as order:
            order.note("authorized")
    return Response(status_code=204)


@app.post("/paid")
async def paid(request: Request):
    form = await request.json()
    order_id = os.environ["MERCHANT_SERVER_ORDER_ID"]
    if form["razorpay_order_id"] != order_id:
        return Response(status_code=400)
    message = f"{order_id}|{form['razorpay_payment_id']}".encode()
    expected = signature(os.environ["MERCHANT_CHECKOUT_SECRET"], message)
    if not hmac.compare_digest(expected, form["razorpay_signature"]):
        return Response(status_code=400)
    with open_order(order_id) as order:
        if order.claim("delivered"):
            deliver_basket(order, form["razorpay_payment_id"])
    return {"ok": True}
