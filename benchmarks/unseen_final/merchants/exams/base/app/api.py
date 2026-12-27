import os

import razorpay
from fastapi import APIRouter, HTTPException, Request

from .schemas import CheckoutResult
from .services import exam_service

router = APIRouter()
client = razorpay.Client(auth=("rzp_test_key", os.environ["MERCHANT_CHECKOUT_SECRET"]))


@router.post("/webhook")
async def receive_webhook(request: Request):
    body = await request.body()
    try:
        client.utility.verify_webhook_signature(
            body.decode(),
            request.headers.get("X-Razorpay-Signature"),
            os.environ["MERCHANT_WEBHOOK_SECRET"],
        )
    except razorpay.SignatureVerificationError:
        raise HTTPException(status_code=400, detail="signature") from None
    data = await request.json()
    if data["event"] != "payment.captured":
        return {"handled": False}
    exam_service.unlock(data["payload"]["payment"]["entity"]["id"])
    return {"handled": True}


@router.post("/checkout")
async def finish_checkout(result: CheckoutResult):
    if result.razorpay_order_id != os.environ["MERCHANT_SERVER_ORDER_ID"]:
        raise HTTPException(status_code=400, detail="order")
    try:
        client.utility.verify_payment_signature(result.model_dump())
    except razorpay.SignatureVerificationError:
        raise HTTPException(status_code=400, detail="signature") from None
    exam_service.unlock(result.razorpay_payment_id)
    return {"unlocked": True}
