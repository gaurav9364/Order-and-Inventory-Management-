import os
import uuid
from pathlib import Path

import fakeredis
import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from redis import Redis
from sqlalchemy import delete
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.auth import get_auth_db, hash_password
from app.cache import ProductCache, get_cache
from app.db import make_engine, get_db
from app.main import app
from app.models import AuthSession, User, Customer, Order, OrderItem, Product
from app.shipping import ShippingClient, get_shipping


@pytest.fixture(scope="session")
def db_engine(tmp_path_factory):
    url = os.getenv("TEST_DATABASE_URL")
    if url:
        # Deliberate safety barrier: never clear the application's main database.
        parsed = make_url(url)
        if parsed.get_backend_name() != "postgresql" or parsed.database != "orderflow_test":
            raise RuntimeError("TEST_DATABASE_URL must point to dedicated PostgreSQL DB orderflow_test")
    else:
        url = "sqlite:///" + str(tmp_path_factory.mktemp("db") / "test.db")
    engine = make_engine(url)
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def cache():
    url = os.getenv("TEST_REDIS_URL")
    client = Redis.from_url(url) if url else fakeredis.FakeRedis()
    prefix = f"orderflow:test:{uuid.uuid4().hex}:"
    instance = ProductCache(client, ttl=60, prefix=prefix)
    yield instance
    keys = list(client.scan_iter(match=prefix + "*"))
    if keys:
        client.delete(*keys)
    client.close()


@pytest.fixture
def shipping():
    def handler(request: httpx.Request):
        assert request.url.path == "/quote"
        count = int(request.url.params["item_count"])
        return httpx.Response(200, json={"fee": str(40 + 5 * count), "currency": "INR"})
    return ShippingClient("http://shipping.test", transport=httpx.MockTransport(handler),
                          sleeper=lambda _: None)


@pytest.fixture
def client(db_engine, cache, shipping):
    def clear():
        with db_engine.begin() as conn:
            for model in (OrderItem, Order, Product, Customer, AuthSession, User):
                conn.execute(delete(model))
    clear()
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)

    def override_db():
        with factory() as session:
            yield session

    with factory() as session:
        session.add(User(name="Test Admin", email="admin@example.com", password_hash=hash_password("test-admin-password"), role="ADMIN", active=True))
        session.commit()

    app.dependency_overrides.update({
        get_db: override_db,
        get_auth_db: override_db,
        get_cache: lambda: cache,
        get_shipping: lambda: shipping,
    })
    with TestClient(app) as c:
        login = c.post("/api/v1/auth/login", json={"email":"admin@example.com", "password":"test-admin-password"})
        assert login.status_code == 200, login.text
        c.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        yield c
    app.dependency_overrides.clear()
    clear()


@pytest.fixture
def sample(client):
    c = client.post("/api/v1/customers", json={"name": "Demo Customer", "email": "demo@example.com"})
    p = client.post("/api/v1/products", json={"sku": "KB-01", "name": "Keyboard",
                                            "price": "1200.00", "stock": 10})
    assert c.status_code == p.status_code == 201
    return c.json(), p.json()
