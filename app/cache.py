"""Cache-aside caching with TTL jitter, negative caching, and expiry-aware values.

Designed to degrade gracefully: if Redis is unreachable, cache functions act as a
cache miss so PostgreSQL still serves every redirect (cache is an accelerator, not source of truth).
"""

import json
import random
import time

import redis as redis_lib

from app.config import settings
from app.redis_client import get_redis

KEY_PREFIX = "url:"
NULL_SENTINEL = "__NULL__"

# Result statuses returned by get_cached_url
MISS = "miss"
HIT = "hit"
NOT_FOUND = "not_found"
EXPIRED = "expired"


def get_cached_url(code: str) -> tuple[str, str | None]:
    """Return (status, url_or_None).

    status is one of:
      - MISS:      not in cache -> caller must query PostgreSQL
      - HIT:       cached valid URL -> return 302 redirect immediately
      - NOT_FOUND: negative cache entry -> return 404 fast without hitting Postgres
      - EXPIRED:   cached entry whose link TTL has elapsed -> return 410 Gone
    """
    if not settings.cache_enabled:
        return MISS, None
    try:
        raw = get_redis().get(f"{KEY_PREFIX}{code}")
    except redis_lib.RedisError:
        return MISS, None

    if raw is None:
        return MISS, None
    if raw == NULL_SENTINEL:
        return NOT_FOUND, None

    data = json.loads(raw)
    exp = data.get("exp")
    if exp is not None and exp <= time.time():
        return EXPIRED, None
    return HIT, data["u"]


def set_cached_url(code: str, url: str, expires_at_epoch: float | None = None) -> None:
    if not settings.cache_enabled:
        return
    # Jitter (+0..10% of TTL) spreads expirations out so hot keys don't all expire at once (stampede).
    ttl = settings.cache_ttl_seconds + int(settings.cache_ttl_seconds * random.uniform(0.0, 0.1))
    if expires_at_epoch is not None:
        # Never keep a link in cache longer than the link itself lives.
        remaining = max(1, int(expires_at_epoch - time.time()))
        ttl = min(ttl, remaining)
    payload = json.dumps({"u": url, "exp": expires_at_epoch})
    try:
        get_redis().setex(f"{KEY_PREFIX}{code}", ttl, payload)
    except redis_lib.RedisError:
        pass


def set_negative_cache(code: str) -> None:
    """Cache non-existent codes briefly to protect PostgreSQL from invalid-code spam."""
    if not settings.cache_enabled:
        return
    try:
        get_redis().setex(
            f"{KEY_PREFIX}{code}", settings.negative_cache_ttl_seconds, NULL_SENTINEL
        )
    except redis_lib.RedisError:
        pass


def invalidate_cache(code: str) -> None:
    try:
        get_redis().delete(f"{KEY_PREFIX}{code}")
    except redis_lib.RedisError:
        pass
