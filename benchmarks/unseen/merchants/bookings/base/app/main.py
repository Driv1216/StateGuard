from fastapi import FastAPI

from . import payments

app = FastAPI(title="Bookings")
app.include_router(payments.router)
