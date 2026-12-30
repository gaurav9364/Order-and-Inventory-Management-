from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import httpx
import pytest

from app.main import app
# No direct ORM access: integration tests exercise the HTTP boundary.
from app.shipping import ShippingClient, get_shipping


def make_order(customer, product, qty=2):
    return {"customer_id": customer["id"], "postal_code": "201310",
            "items": [{"product_id": product["id"], "quantity": qty}]}


def place(client, body, key="test-order-0001"):
    return client.post("/api/v1/orders", json=body, headers={"Idempotency-Key": key})


def stock(client, product):
    r = client.get(f'/api/v1/products/{product["id"]}')
    assert r.status_code == 200
    return r.json()["stock"]


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json()["database"] == "ok"
    assert client.get("/openapi.json").status_code == 200


def test_customers(client, sample):
    customer, _ = sample
    assert client.get(f'/api/v1/customers/{customer["id"]}').json()["name"] == "Demo Customer"
    assert client.get("/api/v1/customers?limit=1&offset=0").status_code == 200
    assert client.post("/api/v1/customers", json={"name": "Duplicate", "email": "DEMO@example.com"}).status_code == 409
    assert client.post("/api/v1/customers", json={"name": "Somebody", "email": "not-an-email"}).status_code == 422
    assert client.patch(f'/api/v1/customers/{customer["id"]}', json={"name": "Updated"}).json()["name"] == "Updated"


def test_product_validation_and_update(client, sample):
    _, product = sample
    assert client.post("/api/v1/products", json={"name": "Dup", "sku": "kb-01", "price": "1.00"}).status_code == 409
    assert client.post("/api/v1/products", json={"name": "Invalid", "sku": "x", "price": "-1"}).status_code == 422
    assert client.post("/api/v1/products", json={"name": "Invalid", "sku": "y", "price": "1.001"}).status_code == 422
    assert client.patch(f'/api/v1/products/{product["id"]}', json={"price": "1500.00"}).status_code == 200
    assert Decimal(client.get(f'/api/v1/products/{product["id"]}').json()["price"]) == Decimal("1500.00")
    assert client.patch(f'/api/v1/products/{product["id"]}', json={}).status_code == 422
    assert client.patch(f'/api/v1/products/{product["id"]}', json={"price": None}).status_code == 422


def test_stock_adjustment_and_cache(client, sample, cache):
    _, product = sample
    path = f'/api/v1/products/{product["id"]}'
    assert client.get(path).headers["X-Cache"] == "MISS"
    assert client.get(path).headers["X-Cache"] == "HIT"
    assert client.post(path + "/stock", json={"delta": -11}).status_code == 409
    assert client.post(path + "/stock", json={"delta": 5}).json()["stock"] == 15
    assert client.get(path).headers["X-Cache"] == "MISS"
    assert client.get(path).json()["stock"] == 15
    assert client.post(path + "/stock", json={"delta": 0}).status_code == 422


def test_order_placement_totals_and_cache(client, sample):
    customer, product = sample
    assert stock(client, product) == 10  # prime cache
    r = place(client, make_order(customer, product))
    assert r.status_code == 201, r.text
    assert r.headers["Idempotency-Replayed"] == "false"
    result = r.json()
    assert Decimal(result["subtotal"]) == Decimal("2400.00")
    assert Decimal(result["shipping_fee"]) == Decimal("50.00")
    assert Decimal(result["total"]) == Decimal("2450.00")
    assert stock(client, product) == 8
    assert client.get(f'/api/v1/orders/{result["id"]}').json()["id"] == result["id"]
    assert len(client.get(f'/api/v1/orders?customer_id={customer["id"]}').json()) == 1


def test_idempotent_replay_and_conflict(client, sample):
    customer, product = sample
    first = place(client, make_order(customer, product))
    replay = place(client, make_order(customer, product))
    assert (first.status_code, replay.status_code) == (201, 200)
    assert replay.headers["Idempotency-Replayed"] == "true"
    assert replay.json()["id"] == first.json()["id"]
    assert place(client, make_order(customer, product, 3)).status_code == 409
    assert stock(client, product) == 8


def test_insufficient_stock_rolls_back_all_lines(client, sample):
    customer, product = sample
    second = client.post("/api/v1/products", json={"sku": "M-01", "name": "Mouse",
                                                  "price": "500.00", "stock": 1}).json()
    body = make_order(customer, product)
    body["items"].append({"product_id": second["id"], "quantity": 2})
    r = place(client, body)
    assert r.status_code == 409
    assert stock(client, product) == 10
    assert stock(client, second) == 1
    assert client.get("/api/v1/orders").json() == []


def test_order_validation(client, sample):
    customer, product = sample
    body = make_order(customer, product)
    assert client.post("/api/v1/orders", json=body).status_code == 422
    assert place(client, make_order(customer, product, 0)).status_code == 422
    body["items"] += body["items"]
    assert place(client, body).status_code == 422
    body = make_order(customer, product)
    body["postal_code"] = "abc"
    assert place(client, body).status_code == 422


def test_cancel_restores_once_and_retains_price_snapshot(client, sample):
    customer, product = sample
    r = place(client, make_order(customer, product)).json()
    assert stock(client, product) == 8
    client.patch(f'/api/v1/products/{product["id"]}', json={"price": "999.00"})
    path = f'/api/v1/orders/{r["id"]}/cancel'
    cancelled = client.post(path)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert Decimal(cancelled.json()["items"][0]["unit_price"]) == Decimal("1200.00")
    assert stock(client, product) == 10
    assert client.post(path).status_code == 200
    assert stock(client, product) == 10
    assert place(client, make_order(customer, product)).json()["status"] == "CANCELLED"


def test_inactive_customer_or_product(client, sample):
    customer, product = sample
    client.patch(f'/api/v1/customers/{customer["id"]}', json={"active": False})
    assert place(client, make_order(customer, product)).status_code == 409
    client.patch(f'/api/v1/customers/{customer["id"]}', json={"active": True})
    client.patch(f'/api/v1/products/{product["id"]}', json={"active": False})
    assert place(client, make_order(customer, product)).status_code == 409


def test_provider_failure_has_no_database_effect(client, sample):
    c, p = sample
    failing = ShippingClient("http://shipping.test", transport=httpx.MockTransport(
        lambda _: httpx.Response(503)), sleeper=lambda _: None)
    app.dependency_overrides[get_shipping] = lambda: failing
    assert place(client, make_order(c, p)).status_code == 503
    assert stock(client, p) == 10
    assert client.get("/api/v1/orders").json() == []


def test_replay_without_shipping_provider(client, sample):
    c, p = sample
    assert place(client, make_order(c, p)).status_code == 201
    failing = ShippingClient("http://shipping.test", transport=httpx.MockTransport(
        lambda _: httpx.Response(503)), sleeper=lambda _: None)
    app.dependency_overrides[get_shipping] = lambda: failing
    assert place(client, make_order(c, p)).status_code == 200
    assert stock(client, p) == 8


def test_concurrent_purchases_no_oversell(client, sample, db_engine):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL row locks")
    c1, p = sample
    c2 = client.post("/api/v1/customers", json={"name": "Other", "email": "other@example.com"}).json()
    def purchase(pair):
        c, key = pair
        return place(client, make_order(c, p, 7), key)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(purchase, [(c1, "concurrent-buy-1"), (c2, "concurrent-buy-2")]))
    assert sorted(r.status_code for r in results) == [201, 409]
    assert stock(client, p) == 3


def test_concurrent_duplicate_orders(client, sample, db_engine):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL advisory locks")
    c, p = sample
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: place(client, make_order(c, p)), range(2)))
    assert sorted(r.status_code for r in results) == [200, 201]
    assert results[0].json()["id"] == results[1].json()["id"]
    assert stock(client, p) == 8
