"""Atomic token-bucket rate limiter implemented with a Redis Lua script.

Running the check-and-decrement inside one Lua script makes it ATOMIC in Redis:
two concurrent API instances cannot both read 1 token and both spend it (no race condition).
"""

import math
import time

import redis as redis_lib
from fastapi import HTTPException, Request

from app.config import settings
from app.redis_client import get_redis

TOKEN_BUCKET_SCRIPT = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill_rate = tonumber(ARGV[2])
local now_ms = tonumber(ARGV[3])
local requested = tonumber(ARGV[4])

local bucket = redis.call("HMGET", key, "tokens", "ts")
local tokens = tonumber(bucket[1])
local ts = tonumber(bucket[2])

if tokens == nil then
    tokens = capacity
    ts = now_ms
end

local elapsed = math.max(0, now_ms - ts) / 1000.0
tokens = math.min(capacity, tokens + elapsed * refill_rate)

local allowed = 0
local retry_after_ms = 0
if tokens >= requested then
    allowed = 1
    tokens = tokens - requested
else
    retry_after_ms = math.ceil(((requested - tokens) / refill_rate) * 1000.0)
end

redis.call("HMSET", key, "tokens", tostring(tokens), "ts", tostring(now_ms))
redis.call("PEXPIRE", key, math.ceil((capacity / refill_rate) * 2 * 1000))

return {allowed, retry_after_ms}
"""


def allow_request(key: str, capacity: int, refill_rate: float, now_ms: int | None = None) -> tuple[bool, int]:
    """Pure token-bucket mechanism: return (allowed, retry_after_seconds).

    Policy (whether rate limiting is enabled) lives in check_rate_limit, not here.
    """
    if now_ms is None:
        now_ms = int(time.time() * 1000)

    try:
        allowed, retry_ms = get_redis().eval(
            TOKEN_BUCKET_SCRIPT, 1, key, capacity, refill_rate, now_ms, 1
        )
    except redis_lib.RedisError:
        # Fail-open: if Redis is down, don't take the whole API down for rate limiting.
        return True, 0

    return bool(allowed), math.ceil(int(retry_ms) / 1000.0)


def check_rate_limit(request: Request) -> None:
    if not settings.rate_limit_enabled:
        return
    client_ip = request.client.host if request.client else "unknown"
    allowed, retry_after = allow_request(
        f"rl:create:{client_ip}", settings.rate_limit_capacity, settings.rate_limit_refill_per_sec
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many link creation requests. Please slow down.",
            headers={"Retry-After": str(max(1, retry_after))},
        )
