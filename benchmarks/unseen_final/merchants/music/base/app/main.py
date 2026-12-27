import hmac
import os
from hashlib import sha256

from fastapi import FastAPI, HTTPException, Request

from .library import add_album_once

app = FastAPI()


def on_captured(payload):
    add_album_once(payload["payment"]["entity"]["id"])


def ignore(payload):
    return None


HANDLERS = {"payment.captured": on_captured, "payment.authorized": ignore}


@app.post("/webhook")
async def webhook(request: Request):
    body = await request.body()
    secret = os.environ["MERCHANT_WEBHOOK_SECRET"].encode()
    signature = hmac.new(secret, body, sha256).hexdigest()
    if signature != request.headers["X-Razorpay-Signature"]:
        raise HTTPException(status_code=400)
    event = await request.json()
    handler = HANDLERS.get(event["event"], ignore)
    handler(event["payload"])
    return {"ok": True}
