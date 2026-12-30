"""Run against a running OrderFlow server. Creates unique demo rows; no data is deleted."""
import argparse
import getpass
import os
from decimal import Decimal
from uuid import uuid4

import httpx


def run(base_url: str, email: str, password: str):
    suffix = uuid4().hex[:10]
    prefix = "/api/v1"
    with httpx.Client(base_url=base_url, timeout=15, trust_env=False) as client:
        def call(method, path, expected=200, **kwargs):
            response = client.request(method, path, **kwargs)
            if response.status_code != expected:
                raise RuntimeError(f"{method} {path}: expected {expected}, "
                                   f"got {response.status_code}: {response.text}")
            print(f"PASS {method} {path} -> {response.status_code}")
            return response

        login = call("POST", prefix + "/auth/login", json={"email": email, "password": password}).json()
        client.headers["Authorization"] = "Bearer " + login["access_token"]
        call("GET", "/health")
        readiness = call("GET", "/ready").json()
        if readiness["redis"] != "ok":
            raise RuntimeError("Redis is not ready; check service configuration")
        customer = call("POST", prefix + "/customers", 201, json={
            "name": "Smoke Test Customer", "email": f"smoke-{suffix}@example.com",
        }).json()
        product = call("POST", prefix + "/products", 201, json={
            "sku": f"DEMO-{suffix}", "name": "Demo keyboard", "price": "1200.00", "stock": 10,
        }).json()
        path = f'{prefix}/products/{product["id"]}'
        first = call("GET", path)
        second = call("GET", path)
        assert first.headers["X-Cache"] == "MISS"
        assert second.headers["X-Cache"] == "HIT"
        body = {"customer_id": customer["id"], "postal_code": "201310",
                "items": [{"product_id": product["id"], "quantity": 2}]}
        headers = {"Idempotency-Key": f"smoke-{suffix}"}
        order = call("POST", prefix + "/orders", 201, json=body, headers=headers).json()
        assert Decimal(order["subtotal"]) == Decimal("2400.00")
        assert Decimal(order["shipping_fee"]) == Decimal("50.00")
        assert Decimal(order["total"]) == Decimal("2450.00")
        replay = call("POST", prefix + "/orders", 200, json=body, headers=headers)
        assert replay.json()["id"] == order["id"]
        assert replay.headers["Idempotency-Replayed"] == "true"
        assert call("GET", path).json()["stock"] == 8
        conflict_body = {**body, "items": [{"product_id": product["id"], "quantity": 3}]}
        call("POST", prefix + "/orders", 409, json=conflict_body, headers=headers)
        bad_body = {**body, "items": [{"product_id": product["id"], "quantity": 99}]}
        call("POST", prefix + "/orders", 409, json=bad_body,
             headers={"Idempotency-Key": f"bad-{suffix}"})
        assert call("GET", path).json()["stock"] == 8
        cancel = f'{prefix}/orders/{order["id"]}/cancel'
        assert call("POST", cancel).json()["status"] == "CANCELLED"
        assert call("POST", cancel).json()["status"] == "CANCELLED"
        assert call("GET", path).json()["stock"] == 10
        call("POST", prefix + "/auth/logout", 204)
        print(f"SUCCESS: customer={customer['id']} product={product['id']} "
              f"order={order['id']}; confirmed then cancelled, stock restored.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", default=os.getenv("ORDERFLOW_EMAIL"))
    args = parser.parse_args()
    email = args.email or input("Admin email: ").strip()
    password = os.getenv("ORDERFLOW_PASSWORD") or getpass.getpass("Admin password: ")
    run(args.base_url.rstrip("/"), email, password)
