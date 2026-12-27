"""The two signature checks of the Razorpay SDK, so the benchmark needs no download."""

import hashlib
import hmac


class SignatureVerificationError(ValueError):
    pass


def _check(secret, message, signature):
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise SignatureVerificationError("signature does not match")


class _Utility:
    def __init__(self, secret):
        self._secret = secret

    def verify_webhook_signature(self, body, signature, secret):
        _check(secret, body if isinstance(body, bytes) else body.encode(), signature)

    def verify_payment_signature(self, parameters):
        message = f"{parameters['razorpay_order_id']}|{parameters['razorpay_payment_id']}"
        _check(self._secret, message.encode(), parameters["razorpay_signature"])


class Client:
    def __init__(self, auth):
        self.utility = _Utility(auth[1])
