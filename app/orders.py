import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Customer, Order, OrderItem, Product
from app.schemas import OrderCreate, OrderRead, Quote


def request_hash(payload: OrderCreate) -> str:
    canonical = {
        "customer_id": payload.customer_id,
        "postal_code": payload.postal_code,
        "items": sorted((line.product_id, line.quantity) for line in payload.items),
    }
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def existing_order(db: Session, key: str, fingerprint: str) -> Order | None:
    order = db.scalar(select(Order).where(Order.idempotency_key == key))
    if order and order.request_hash != fingerprint:
        raise HTTPException(409, "Idempotency-Key already used with a different request")
    return order


def lock_idempotency_key(db: Session, key: str) -> None:
    # Cross-process, transaction-scoped lock in PostgreSQL, released at commit/rollback.
    if db.get_bind().dialect.name == "postgresql":
        lock_id = int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big", signed=True)
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": lock_id})


def create_order(db: Session, payload: OrderCreate, key: str, fingerprint: str,
                 quote: Quote) -> tuple[OrderRead, bool, list[int]]:
    # Caller must not have an active transaction. All stock writes + order inserts
    # are atomic. Product locks always follow ascending IDs to reduce deadlocks.
    with db.begin():
        lock_idempotency_key(db, key)
        existing = existing_order(db, key, fingerprint)
        if existing:
            return OrderRead.model_validate(existing), True, []
        customer = db.scalar(select(Customer).where(Customer.id == payload.customer_id).with_for_update())
        if customer is None:
            raise HTTPException(404, "Customer not found")
        if not customer.active:
            raise HTTPException(409, "Customer is inactive")

        quantities = {line.product_id: line.quantity for line in payload.items}
        products = db.scalars(select(Product).where(Product.id.in_(quantities))
                              .order_by(Product.id).with_for_update()).all()
        if len(products) != len(quantities):
            raise HTTPException(404, "One or more products not found")

        subtotal = Decimal("0.00")
        order_items = []
        for product in products:
            quantity = quantities[product.id]
            if not product.active:
                raise HTTPException(409, f"Product {product.id} is inactive")
            if product.stock < quantity:
                raise HTTPException(409, f"Insufficient stock for product {product.id}")
            product.stock -= quantity
            subtotal += product.price * quantity
            order_items.append(OrderItem(product_id=product.id, quantity=quantity,
                                         unit_price=product.price))

        order = Order(customer_id=customer.id, postal_code=payload.postal_code,
                      status="CONFIRMED", subtotal=subtotal, shipping_fee=quote.fee,
                      total=subtotal + quote.fee, idempotency_key=key,
                      request_hash=fingerprint, items=order_items)
        db.add(order)
        db.flush()  # IDs, constraints, and server-generated values before serialization.
        result = OrderRead.model_validate(order)
    return result, False, list(quantities)


def cancel_order(db: Session, order_id: int) -> tuple[OrderRead, list[int]]:
    with db.begin():
        order = db.scalar(select(Order).where(Order.id == order_id).with_for_update())
        if order is None:
            raise HTTPException(404, "Order not found")
        if order.status == "CANCELLED":
            return OrderRead.model_validate(order), []
        quantities = {line.product_id: line.quantity for line in order.items}
        products = db.scalars(select(Product).where(Product.id.in_(quantities))
                              .order_by(Product.id).with_for_update()).all()
        for product in products:
            if product.stock + quantities[product.id] > 1_000_000_000:
                raise HTTPException(409, "Stock limit would be exceeded")
            product.stock += quantities[product.id]
        order.status = "CANCELLED"
        order.cancelled_at = datetime.now(timezone.utc)
        db.flush()
        result = OrderRead.model_validate(order)
    return result, list(quantities)
