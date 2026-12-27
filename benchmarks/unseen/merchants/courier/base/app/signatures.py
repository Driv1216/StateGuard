import hashlib
import hmac
import os


def _matches(secret, message, received):
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return received is not None and hmac.compare_digest(expected, received)


def valid_webhook(body, received):
    return _matches(os.environ["MERCHANT_WEBHOOK_SECRET"], body, received)


def valid_payment(order_id, payment_id, received):
    message = f"{order_id}|{payment_id}".encode()
    return _matches(os.environ["MERCHANT_CHECKOUT_SECRET"], message, received)
