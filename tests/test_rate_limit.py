from fastapi.testclient import TestClient

from app.config import settings
from app.rate_limit import allow_request


def test_token_bucket_allows_burst_then_blocks():
    now = 1_000_000
    # Capacity 3, refill 1 token/sec -> 3 immediate requests pass, 4th blocked
    results = [allow_request("test:burst", 3, 1.0, now_ms=now)[0] for _ in range(4)]
    assert results == [True, True, True, False]

    # After 1 second, 1 token refilled -> allowed again
    assert allow_request("test:burst", 3, 1.0, now_ms=now + 1000)[0] is True


def test_token_bucket_http_429(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_capacity", 3)
    monkeypatch.setattr(settings, "rate_limit_refill_per_sec", 0.01)

    codes = [
        client.post("/api/v1/links", json={"url": "https://example.com"}).status_code
        for _ in range(5)
    ]
    assert codes[:3] == [201, 201, 201]
    assert 429 in codes[3:]


def test_token_bucket_refills_over_time():
    now = 5_000_000
    for _ in range(2):
        assert allow_request("test:refill", 2, 2.0, now_ms=now)[0] is True
    assert allow_request("test:refill", 2, 2.0, now_ms=now)[0] is False
    # 500ms at 2 tokens/sec = +1 token
    assert allow_request("test:refill", 2, 2.0, now_ms=now + 500)[0] is True
