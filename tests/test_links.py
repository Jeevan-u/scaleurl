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
    assert data["short_url"].endswith(data["short_code"])
    # First inserted row after TRUNCATE ... RESTART IDENTITY gets ID = 1 -> Base62 "1"
    assert data["short_code"] == "1"


def test_same_url_twice_gets_distinct_short_codes(client: TestClient):
    first = client.post("/api/v1/links", json={"url": "https://example.com"}).json()
    second = client.post("/api/v1/links", json={"url": "https://example.com"}).json()
    assert first["short_code"] != second["short_code"]


def test_redirect_and_click_counting(client: TestClient):
    created = client.post("/api/v1/links", json={"url": "https://example.com/landing"}).json()
    code = created["short_code"]

    # follow_redirects=False so we inspect ScaleURL's own HTTP 302 response
    redirect = client.get(f"/{code}", follow_redirects=False)
    assert redirect.status_code == 302
    assert redirect.headers["location"] == "https://example.com/landing"

    client.get(f"/{code}", follow_redirects=False)
    stats = client.get(f"/api/v1/links/{code}")
    assert stats.status_code == 200
    assert stats.json()["click_count"] == 2


def test_unknown_code_returns_404(client: TestClient):
    assert client.get("/doesnotexist", follow_redirects=False).status_code == 404
    assert client.get("/api/v1/links/doesnotexist").status_code == 404


def test_invalid_url_rejected(client: TestClient):
    response = client.post("/api/v1/links", json={"url": "not-a-valid-url"})
    assert response.status_code == 422
