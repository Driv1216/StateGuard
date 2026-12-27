import os

from fastapi import APIRouter, FastAPI, HTTPException, Request, status

from .dispatch import fulfil
from .signatures import valid_payment, valid_webhook

app = FastAPI()
hooks = APIRouter(prefix="/hooks")
checkout = APIRouter(prefix="/checkout")


@hooks.post("/razorpay", status_code=status.HTTP_200_OK)
async def razorpay_hook(request: Request):
    raw = await request.body()
    if not valid_webhook(raw, request.headers.get("x-razorpay-signature")):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED)
    event = await request.json()
    name = event["event"]
    if name not in ("payment.captured",):
        return {"skipped": name}
    entity = event["payload"]["payment"]["entity"]
    await fulfil(entity["id"])
    return {"ok": True}


@checkout.post("/verify")
async def verify_checkout(request: Request):
    data = await request.json()
    order_id = os.environ["MERCHANT_SERVER_ORDER_ID"]
    if data["razorpay_order_id"] != order_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST)
    if not valid_payment(order_id, data["razorpay_payment_id"], data["razorpay_signature"]):
        raise HTTPException(status.HTTP_400_BAD_REQUEST)
    await fulfil(data["razorpay_payment_id"])
    return {"ok": True}


app.include_router(hooks, prefix="/api")
app.include_router(checkout, prefix="/api")
