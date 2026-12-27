from typing import Annotated

from fastapi import Depends, FastAPI, Request

from .memberships import activate_once
from .security import checked_callback, checked_event

app = FastAPI()


@app.post("/webhooks/payments")
async def payment_event(request: Request, event: Annotated[dict, Depends(checked_event)]):
    if event["event"] == "payment.captured":
        payment_id = event["payload"]["payment"]["entity"]["id"]
        activate_once(payment_id, key=request.headers["x-razorpay-event-id"])
    return {"ok": True}


@app.post("/membership/return")
async def membership_return(fields: Annotated[dict, Depends(checked_callback)]):
    activate_once(fields["razorpay_payment_id"])
    return {"active": True}
