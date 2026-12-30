"""Separate, deterministic development-only provider; no real shipment is booked."""
from decimal import Decimal

from fastapi import FastAPI, Query

from app.schemas import Quote

app = FastAPI(title="OrderFlow - Demo Shipping Provider", version="1.0.0")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/quote", response_model=Quote)
def quote(
    postal_code: str = Query(pattern=r"^[1-9][0-9]{5}$"),
    item_count: int = Query(ge=1, le=500_000),
):
    # Sandbox pricing in INR: base 40 + 5 per item. No network costs.
    return Quote(fee=Decimal(40 + 5 * item_count), currency="INR")
