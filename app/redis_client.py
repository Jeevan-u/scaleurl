import redis

from app.config import settings

_client: redis.Redis | None = None


def get_redis() -> redis.Redis:
    """Return a shared thread-safe Redis client (decode_responses=True for str values)."""
    global _client
    if _client is None:
        _client = redis.Redis.from_url(
            settings.redis_url, decode_responses=True, socket_connect_timeout=2, socket_timeout=10
        )
    return _client
