from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "postgresql+psycopg://orderflow:orderflow_dev@localhost:5432/orderflow"
    redis_url: str = "redis://localhost:6379/0"
    shipping_api_url: str = "http://localhost:8001"
    cache_ttl_seconds: int = Field(default=60, ge=1, le=3600)
    shipping_timeout_seconds: float = Field(default=2, gt=0, le=15)
    shipping_retries: int = Field(default=3, ge=1, le=5)


@lru_cache
def settings() -> Settings:
    return Settings()
