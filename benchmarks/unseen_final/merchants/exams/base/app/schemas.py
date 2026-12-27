from pydantic import BaseModel


class CheckoutResult(BaseModel):
    razorpay_payment_id: str
    razorpay_order_id: str
    razorpay_signature: str
