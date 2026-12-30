from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from app.auth import hash_password, verify_password
from app.models import AuthSession, User

PREFIX = "/api/v1"


def login(client, email, password):
    res = client.post(PREFIX + "/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def make_account(client, role, email):
    res = client.post(PREFIX + "/users", json={"name": role.title(), "email": email,
                       "password": "a-long-demo-password", "role": role})
    assert res.status_code == 201, res.text
    assert "password_hash" not in res.json()
    return login(client, email, "a-long-demo-password")


def test_password_hash():
    a = hash_password("a-strong-password")
    b = hash_password("a-strong-password")
    assert a != b
    assert verify_password("a-strong-password", a)
    assert not verify_password("incorrect", a)
    assert not verify_password("x", "broken")


def test_requires_login_and_wrong_password(client):
    client.headers.pop("Authorization")
    assert client.get(PREFIX + "/products").status_code == 401
    assert client.post(PREFIX + "/auth/login", json={"email":"admin@example.com", "password":"wrong"}).status_code == 401


def test_viewer_is_read_only(client):
    token = make_account(client, "VIEWER", "viewer@example.com")
    headers = {"Authorization": "Bearer " + token}
    assert client.get(PREFIX + "/dashboard", headers=headers).status_code == 200
    assert client.get(PREFIX + "/products", headers=headers).status_code == 200
    assert client.post(PREFIX + "/customers", headers=headers, json={"name":"No","email":"no@example.com"}).status_code == 403
    assert client.get(PREFIX + "/users", headers=headers).status_code == 403


def test_operator_permissions(client):
    token = make_account(client, "OPERATOR", "operator@example.com")
    headers = {"Authorization": "Bearer " + token}
    assert client.post(PREFIX + "/customers", headers=headers, json={"name":"OK","email":"ok@example.com"}).status_code == 201
    assert client.post(PREFIX + "/products", headers=headers, json={"sku":"NO","name":"No","price":"3", "stock":1}).status_code == 403
    assert client.post(PREFIX + "/users", headers=headers, json={"name":"No","email":"no@example.com","password":"long-password123","role":"ADMIN"}).status_code == 403


def test_logout_and_expiry(client, db_engine):
    token = login(client,"admin@example.com","test-admin-password")
    headers = {"Authorization":"Bearer "+token}
    assert client.get(PREFIX + "/auth/me", headers=headers).status_code == 200
    assert client.post(PREFIX + "/auth/logout", headers=headers).status_code == 204
    assert client.get(PREFIX + "/auth/me", headers=headers).status_code == 401
    token = login(client,"admin@example.com","test-admin-password")
    with db_engine.begin() as conn:
        conn.execute(update(AuthSession).values(expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)))
    assert client.get(PREFIX + "/auth/me", headers={"Authorization":"Bearer "+token}).status_code == 401


def test_dashboard_real_values(client, sample):
    customer, product = sample
    res = client.post(PREFIX+"/orders", json={"customer_id":customer["id"], "postal_code":"201310",
        "items":[{"product_id":product["id"],"quantity":6}]}, headers={"Idempotency-Key":"dashboard-order"})
    assert res.status_code == 201, res.text
    d = client.get(PREFIX + "/dashboard").json()
    assert d["orders"] == d["confirmed"] == 1
    assert d["customers"] == d["products"] == d["low_stock_count"] == 1
    assert float(d["revenue"]) == 7270
    assert len(d["sales"]) == 7 and d["recent_orders"][0]["id"] == res.json()["id"]
    assert client.post(PREFIX+f"/orders/{res.json()['id']}/cancel").status_code == 200
    assert float(client.get(PREFIX+"/dashboard").json()["revenue"]) == 0
