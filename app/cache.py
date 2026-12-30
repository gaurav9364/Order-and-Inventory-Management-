import logging
from functools import lru_cache

from pydantic import ValidationError
from redis import Redis
from redis.exceptions import RedisError

from app.config import settings
from app.schemas import ProductRead

logger = logging.getLogger(__name__)


class ProductCache:
    def __init__(self, client, ttl: int = 60, prefix: str = "orderflow:product:"):
        self.client, self.ttl, self.prefix = client, ttl, prefix

    def key(self, product_id: int) -> str:
        return f"{self.prefix}{product_id}"

    def get(self, product_id: int) -> ProductRead | None:
        try:
            value = self.client.get(self.key(product_id))
            if value:
                return ProductRead.model_validate_json(value)
        except (RedisError, ValidationError):
            logger.warning("Cache read failed; falling back to database", exc_info=True)
        return None

    def put(self, product: ProductRead) -> None:
        try:
            self.client.setex(self.key(product.id), self.ttl, product.model_dump_json())
        except RedisError:
            logger.warning("Cache write failed; continuing without cache", exc_info=True)

    def invalidate(self, *product_ids: int) -> None:
        if not product_ids:
            return
        try:
            self.client.delete(*(self.key(pid) for pid in product_ids))
        except RedisError:
            logger.warning("Cache invalidation failed; cached entries expire by TTL", exc_info=True)

    def healthy(self) -> bool:
        try:
            return bool(self.client.ping())
        except RedisError:
            return False


@lru_cache
def get_cache() -> ProductCache:
    config = settings()
    client = Redis.from_url(config.redis_url, socket_connect_timeout=1, socket_timeout=1)
    return ProductCache(client, config.cache_ttl_seconds)
