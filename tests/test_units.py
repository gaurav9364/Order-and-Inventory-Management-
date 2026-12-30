import httpx
import pytest
from redis.exceptions import ConnectionError

from app.cache import ProductCache
from app.orders import request_hash
from app.schemas import OrderCreate
from app.shipping import ShippingClient, ShippingUnavailable


def test_hash_order_independent():
    base = {"customer_id": 1, "postal_code": "201310",
            "items": [{"product_id": 1, "quantity": 2}, {"product_id": 2, "quantity": 3}]}
    first = OrderCreate.model_validate(base)
    second = OrderCreate.model_validate({**base, "items": list(reversed(base["items"]))})
    assert request_hash(first) == request_hash(second)


def test_shipping_retries_then_succeeds():
    attempts = []
    delays = []
    def handler(request):
        attempts.append(request)
        if len(attempts) < 3:
            return httpx.Response(503)
        return httpx.Response(200, json={"fee": "50.00", "currency": "INR"})
    shipping = ShippingClient("http://shipping.test", transport=httpx.MockTransport(handler),
                              sleeper=delays.append)
    assert str(shipping.quote("201310", 2).fee) == "50.00"
    assert len(attempts) == 3
    assert delays == [0.2, 0.4]


def test_shipping_nonretryable_error():
    attempts = []
    def handler(request):
        attempts.append(request)
        return httpx.Response(400)
    shipping = ShippingClient("http://shipping.test", transport=httpx.MockTransport(handler),
                              sleeper=lambda _: None)
    with pytest.raises(ShippingUnavailable):
        shipping.quote("201310", 2)
    assert len(attempts) == 1


def test_shipping_invalid_response():
    shipping = ShippingClient("http://shipping.test", transport=httpx.MockTransport(
        lambda _: httpx.Response(200, json={"fee": "-1", "currency": "USD"})),
        sleeper=lambda _: None)
    with pytest.raises(ShippingUnavailable):
        shipping.quote("201310", 2)


def test_cache_unavailable_falls_back():
    class Down:
        def get(self, *_):
            raise ConnectionError("offline")
        def delete(self, *_):
            raise ConnectionError("offline")
        def ping(self):
            raise ConnectionError("offline")
    cache = ProductCache(Down())
    assert cache.get(1) is None
    cache.invalidate(1)
    assert not cache.healthy()
