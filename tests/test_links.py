from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient


def test_health(client: TestClient):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_link(client: TestClient):
    response = client.post("/api/v1/links", json={"url": "https://example.com/blog/post-1"})
    assert response.status_code == 201

    data = response.json()
    assert data["original_url"] == "https://example.com/blog/post-1"
    assert data["click_count"] == 0
    assert data["short_code"] == "1"  # ID 1 in Base62
    assert data["short_url"].endswith(data["short_code"])


def test_custom_alias_and_conflict(client: TestClient):
    resp = client.post(
        "/api/v1/links", json={"url": "https://example.com", "custom_code": "my-link_1"}
    )
    assert resp.status_code == 201
    assert resp.json()["short_code"] == "my-link_1"

    dup = client.post(
        "/api/v1/links", json={"url": "https://other.com", "custom_code": "my-link_1"}
    )
    assert dup.status_code == 409

    reserved = client.post(
        "/api/v1/links", json={"url": "https://other.com", "custom_code": "health"}
    )
    assert reserved.status_code == 400

    bad_chars = client.post(
        "/api/v1/links", json={"url": "https://other.com", "custom_code": "bad$code"}
    )
    assert bad_chars.status_code == 422


def test_redirect_cache_and_async_analytics_worker(client: TestClient):
    from app.analytics import process_pending_once
    from app.cache import HIT, get_cached_url

    created = client.post("/api/v1/links", json={"url": "https://example.com/landing"}).json()
    code = created["short_code"]

    # 1st redirect: cache miss -> queries Postgres -> populates cache -> queues click event
    r1 = client.get(f"/{code}", follow_redirects=False)
    assert r1.status_code == 302
    assert r1.headers["location"] == "https://example.com/landing"

    status, cached_url = get_cached_url(code)
    assert status == HIT
    assert cached_url == "https://example.com/landing"

    # 2 more redirects served from Redis cache (hot path does no DB read)
    client.get(f"/{code}", follow_redirects=False)
    client.get(f"/{code}", follow_redirects=False)

    # Analytics processed asynchronously by worker
    processed = process_pending_once()
    assert processed == 3

    analytics = client.get(f"/api/v1/links/{code}/analytics").json()
    assert analytics["total_clicks"] == 3
    assert len(analytics["recent_click_timestamps"]) == 3


def test_negative_cache_for_missing_codes(client: TestClient):
    from app.cache import NOT_FOUND, get_cached_url

    assert client.get("/missing-link", follow_redirects=False).status_code == 404
    status, url = get_cached_url("missing-link")
    assert status == NOT_FOUND and url is None

    # Still returns 404 fast on subsequent requests
    assert client.get("/missing-link", follow_redirects=False).status_code == 404


def test_expired_link_returns_410_even_when_cached(client: TestClient):
    resp = client.post(
        "/api/v1/links", json={"url": "https://example.com/temp", "expires_in_hours": 1}
    ).json()
    code = resp["short_code"]

    # Populate cache while still valid
    assert client.get(f"/{code}", follow_redirects=False).status_code == 302

    # Manually move expiry into the past in BOTH Postgres and cached payload's perspective:
    # here we move DB expiry AND verify an already-cached entry with past `exp` returns 410.
    from app.database import SessionLocal
    from app.models import Link
    from app.cache import set_cached_url

    past_epoch = (datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp()
    with SessionLocal() as session:
        link = session.get(Link, 1)
        link.expires_at = datetime.fromtimestamp(past_epoch, tz=timezone.utc)
        session.commit()

    # Simulate entry cached just before expiry (still within Redis TTL, but link expired)
    set_cached_url(code, "https://example.com/temp", expires_at_epoch=past_epoch)
    assert client.get(f"/{code}", follow_redirects=False).status_code == 410


def test_worker_is_idempotent_on_redelivery(client: TestClient):
    """Simulate a worker crash after DB commit but before XACK: redelivered events must not double-count."""
    from app.analytics import _persist_batch
    from app.redis_client import get_redis
    from app.analytics import STREAM_NAME

    code = client.post("/api/v1/links", json={"url": "https://example.com"}).json()["short_code"]
    r = get_redis()
    entries = []
    for _ in range(5):
        msg_id = r.xadd(STREAM_NAME, {"code": code, "ts": "1700000000.0"})
        entries.append((msg_id, {"code": code, "ts": "1700000000.0"}))

    first = _persist_batch(entries)
    second = _persist_batch(entries)  # exact redelivery after simulated crash

    assert first == 5
    assert second == 0
    stats = client.get(f"/api/v1/links/{code}/analytics").json()
    assert stats["total_clicks"] == 5


def test_invalid_url_rejected(client: TestClient):
    response = client.post("/api/v1/links", json={"url": "not-a-valid-url"})
    assert response.status_code == 422
