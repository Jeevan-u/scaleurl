from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables (or a local .env file)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "ScaleURL"
    database_url: str = "postgresql+psycopg://scaleurl:scaleurl@localhost:5432/scaleurl"
    redis_url: str = "redis://localhost:6379/0"
    base_url: str = "http://localhost:8000"

    # 302 keeps every click passing through our server so analytics stay accurate.
    redirect_status_code: int = 302

    # Cache-aside settings
    cache_enabled: bool = True
    cache_ttl_seconds: int = 3600
    negative_cache_ttl_seconds: int = 30

    # Token-bucket rate limiting on link creation
    rate_limit_enabled: bool = True
    rate_limit_capacity: int = 10
    rate_limit_refill_per_sec: float = 1.0


settings = Settings()
