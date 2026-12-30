import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text, func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth import current_user, admin_only, write_access, router as auth_router
from app.cache import ProductCache, get_cache
from app.db import get_db
from app.models import Customer, Order, Product
from app.orders import cancel_order, create_order, existing_order, request_hash
from app.schemas import (
    CustomerCreate, CustomerPatch, CustomerRead, OrderCreate, OrderRead,
    ProductCreate, ProductPatch, ProductRead, StockAdjustment,
)
from app.shipping import ShippingClient, ShippingUnavailable, get_shipping

logger = logging.getLogger(__name__)
app = FastAPI(
    title="OrderFlow - Order and Inventory Management API",
    version="2.0.0",
    description="Local portfolio API. Monetary amounts are INR. "
                "Use a unique Idempotency-Key for each new order.",
)
api = APIRouter(prefix="/api/v1", dependencies=[Depends(current_user)])
DB = Annotated[Session, Depends(get_db)]
Cache = Annotated[ProductCache, Depends(get_cache)]
Shipping = Annotated[ShippingClient, Depends(get_shipping)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128,
                             pattern=r"^[A-Za-z0-9_.:-]+$")]


@app.get("/", tags=["System"])
def root():
    return RedirectResponse("/app/")


@app.get("/health", tags=["System"])
def health():
    return {"status": "ok"}


@app.get("/ready", tags=["System"])
def ready(db: DB, cache: Cache):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("Database readiness check failed")
        raise HTTPException(503, "Database unavailable")
    redis_ok = cache.healthy()
    return {"status": "ready" if redis_ok else "degraded",
            "database": "ok", "redis": "ok" if redis_ok else "unavailable"}


@api.post("/customers", dependencies=[Depends(write_access)], response_model=CustomerRead, status_code=201, tags=["Customers"])
def add_customer(payload: CustomerCreate, db: DB):
    try:
        with db.begin():
            customer = Customer(**payload.model_dump())
            db.add(customer)
            db.flush()
            result = CustomerRead.model_validate(customer)
        return result
    except IntegrityError:
        raise HTTPException(409, "Email already registered")


@api.get("/customers", response_model=list[CustomerRead], tags=["Customers"])
def list_customers(db: DB, limit: Limit = 20, offset: Offset = 0):
    return db.scalars(select(Customer).order_by(Customer.id).limit(limit).offset(offset)).all()


@api.get("/customers/{customer_id}", response_model=CustomerRead, tags=["Customers"])
def read_customer(customer_id: int, db: DB):
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(404, "Customer not found")
    return customer


@api.patch("/customers/{customer_id}", dependencies=[Depends(write_access)], response_model=CustomerRead, tags=["Customers"])
def update_customer(customer_id: int, payload: CustomerPatch, db: DB):
    with db.begin():
        customer = db.scalar(select(Customer).where(Customer.id == customer_id).with_for_update())
        if customer is None:
            raise HTTPException(404, "Customer not found")
        for key, value in payload.model_dump(exclude_unset=True).items():
            setattr(customer, key, value)
        db.flush()
        result = CustomerRead.model_validate(customer)
    return result


@api.post("/products", dependencies=[Depends(admin_only)], response_model=ProductRead, status_code=201, tags=["Products"])
def add_product(payload: ProductCreate, db: DB):
    try:
        with db.begin():
            product = Product(**payload.model_dump())
            db.add(product)
            db.flush()
            result = ProductRead.model_validate(product)
        return result
    except IntegrityError:
        raise HTTPException(409, "SKU already exists")


@api.get("/products", response_model=list[ProductRead], tags=["Products"])
def list_products(db: DB, limit: Limit = 20, offset: Offset = 0):
    return db.scalars(select(Product).order_by(Product.id).limit(limit).offset(offset)).all()


@api.get("/products/{product_id}", response_model=ProductRead, tags=["Products"])
def read_product(product_id: int, db: DB, cache: Cache, response: Response):
    cached = cache.get(product_id)
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        return cached
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(404, "Product not found")
    result = ProductRead.model_validate(product)
    cache.put(result)
    response.headers["X-Cache"] = "MISS"
    return result


@api.patch("/products/{product_id}", dependencies=[Depends(admin_only)], response_model=ProductRead, tags=["Products"])
def update_product(product_id: int, payload: ProductPatch, db: DB, cache: Cache):
    with db.begin():
        product = db.scalar(select(Product).where(Product.id == product_id).with_for_update())
        if product is None:
            raise HTTPException(404, "Product not found")
        for key, value in payload.model_dump(exclude_unset=True).items():
            setattr(product, key, value)
        db.flush()
        result = ProductRead.model_validate(product)
    cache.invalidate(product_id)
    return result


@api.post("/products/{product_id}/stock", dependencies=[Depends(write_access)], response_model=ProductRead, tags=["Inventory"])
def adjust_stock(product_id: int, payload: StockAdjustment, db: DB, cache: Cache):
    with db.begin():
        product = db.scalar(select(Product).where(Product.id == product_id).with_for_update())
        if product is None:
            raise HTTPException(404, "Product not found")
        new_stock = product.stock + payload.delta
        if not 0 <= new_stock <= 1_000_000_000:
            raise HTTPException(409, "Stock adjustment outside allowed range")
        product.stock = new_stock
        db.flush()
        result = ProductRead.model_validate(product)
    cache.invalidate(product_id)
    return result


@api.post("/orders", dependencies=[Depends(write_access)], response_model=OrderRead, status_code=201,
          responses={200: {"model": OrderRead, "description": "Idempotent replay"}},
          tags=["Orders"])
def add_order(payload: OrderCreate, db: DB, cache: Cache, shipping: Shipping, response: Response,
              idempotency_key: Key):
    fingerprint = request_hash(payload)
    # Short preliminary read, so retries of committed orders need no provider call.
    with db.begin():
        existing = existing_order(db, idempotency_key, fingerprint)
        if existing:
            response.status_code = 200
            response.headers["Idempotency-Replayed"] = "true"
            return OrderRead.model_validate(existing)
    try:
        quote = shipping.quote(payload.postal_code, sum(item.quantity for item in payload.items))
    except ShippingUnavailable:
        # A concurrent request may have succeeded while this quote failed.
        with db.begin():
            existing = existing_order(db, idempotency_key, fingerprint)
            if existing:
                response.status_code = 200
                response.headers["Idempotency-Replayed"] = "true"
                return OrderRead.model_validate(existing)
        raise HTTPException(503, "Shipping provider unavailable; retry with the same key")
    result, replayed, changed_ids = create_order(db, payload, idempotency_key, fingerprint, quote)
    cache.invalidate(*changed_ids)
    response.status_code = 200 if replayed else 201
    response.headers["Idempotency-Replayed"] = "true" if replayed else "false"
    return result


@api.get("/orders", response_model=list[OrderRead], tags=["Orders"])
def list_orders(db: DB, limit: Limit = 20, offset: Offset = 0,
                customer_id: Annotated[int | None, Query(gt=0)] = None):
    query = select(Order)
    if customer_id is not None:
        query = query.where(Order.customer_id == customer_id)
    return db.scalars(query.order_by(Order.id).limit(limit).offset(offset)).all()


@api.get("/orders/{order_id}", response_model=OrderRead, tags=["Orders"])
def read_order(order_id: int, db: DB):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    return order


@api.post("/orders/{order_id}/cancel", dependencies=[Depends(write_access)], response_model=OrderRead, tags=["Orders"])
def cancel(order_id: int, db: DB, cache: Cache):
    result, changed_ids = cancel_order(db, order_id)
    cache.invalidate(*changed_ids)
    return result


@api.get("/dashboard", tags=["Dashboard"])
def dashboard(db: DB):
    today = datetime.now(timezone.utc).date()
    days = [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    confirmed = Order.status == "CONFIRMED"
    total = db.scalar(select(func.coalesce(func.sum(Order.total), 0)).where(confirmed))
    counts = dict(db.execute(select(Order.status, func.count()).group_by(Order.status)).all())
    chart = dict((str(day), amount) for day, amount in db.execute(
        select(func.date(Order.created_at), func.sum(Order.total))
        .where(confirmed, func.date(Order.created_at) >= date.fromisoformat(days[0]))
        .group_by(func.date(Order.created_at))
    ).all())
    low = Product.active.is_(True) & (Product.stock <= 5)
    return {
        "revenue": str(Decimal(total).quantize(Decimal("0.01"))),
        "orders": sum(counts.values()),
        "confirmed": counts.get("CONFIRMED", 0),
        "cancelled": counts.get("CANCELLED", 0),
        "customers": db.scalar(select(func.count()).select_from(Customer)),
        "products": db.scalar(select(func.count()).select_from(Product)),
        "low_stock_count": db.scalar(select(func.count()).select_from(Product).where(low)),
        "sales": [{"date": day, "revenue": str(chart.get(day, 0))} for day in days],
        "recent_orders": [OrderRead.model_validate(order) for order in db.scalars(
            select(Order).order_by(Order.id.desc()).limit(5)).all()],
        "low_stock": [ProductRead.model_validate(product) for product in db.scalars(
            select(Product).where(low).order_by(Product.stock, Product.id).limit(5)).all()],
    }


app.include_router(auth_router)
app.include_router(api)


@app.middleware("http")
async def frontend_security(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/app"):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
    return response


app.mount("/app", StaticFiles(directory=Path(__file__).resolve().parents[1] / "frontend", html=True), name="frontend")
