import logging
import time
from collections.abc import Callable

import httpx
from pydantic import ValidationError

from app.config import settings
from app.schemas import Quote

logger = logging.getLogger(__name__)


class ShippingUnavailable(Exception):
    """The provider failed or returned an invalid quote."""


class ShippingClient:
    def __init__(self, base_url: str, timeout: float = 2, attempts: int = 3,
                 transport=None, sleeper: Callable[[float], None] = time.sleep):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.attempts = attempts
        self.transport = transport
        self.sleeper = sleeper

    def quote(self, postal_code: str, item_count: int) -> Quote:
        # GET is side-effect free, so transient failures can safely be retried.
        with httpx.Client(timeout=self.timeout, transport=self.transport, trust_env=False) as client:
            for attempt in range(self.attempts):
                try:
                    response = client.get(f"{self.base_url}/quote", params={
                        "postal_code": postal_code, "item_count": item_count,
                    })
                    if response.status_code == 429 or 500 <= response.status_code <= 599:
                        raise httpx.HTTPStatusError("Transient shipping error",
                                                    request=response.request, response=response)
                    response.raise_for_status()
                    return Quote.model_validate(response.json())
                except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                    transient = not isinstance(exc, httpx.HTTPStatusError) or (
                        exc.response.status_code == 429 or 500 <= exc.response.status_code <= 599
                    )
                    if not transient or attempt + 1 == self.attempts:
                        raise ShippingUnavailable("Shipping quote unavailable") from exc
                    logger.warning("Shipping attempt %s failed; retrying", attempt + 1)
                    self.sleeper(0.2 * (2 ** attempt))
                except (ValueError, ValidationError) as exc:
                    raise ShippingUnavailable("Shipping provider returned invalid data") from exc
        raise ShippingUnavailable("Shipping quote unavailable")


def get_shipping() -> ShippingClient:
    config = settings()
    return ShippingClient(config.shipping_api_url, config.shipping_timeout_seconds,
                          config.shipping_retries)
