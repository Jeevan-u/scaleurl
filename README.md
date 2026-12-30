# ScaleURL — URL Shortener & Analytics Service

[![CI](https://github.com/Jeevan-u/scaleurl/actions/workflows/ci.yml/badge.svg)](https://github.com/Jeevan-u/scaleurl/actions/workflows/ci.yml)

A URL shortener and click-analytics service built with **FastAPI, PostgreSQL, SQLAlchemy, and Docker**. Designed and built in milestones to explore caching, rate limiting, async analytics pipelines, and high-throughput backend design.

## Architecture

```mermaid
flowchart LR
    Client[Client / Browser] -->|POST /api/v1/links| API[FastAPI Service]
    Client -->|GET /code| API
    API -->|SQLAlchemy ORM| DB[(PostgreSQL)]
```

## API Endpoints

| Method | Path | Description | Status Codes |
|---|---|---|---|
| `POST` | `/api/v1/links` | Create a short URL (`{"url": "https://..."}`) | `201`, `422` |
| `GET` | `/{code}` | Redirect to original URL and record a click | `302`, `404` |
| `GET` | `/api/v1/links/{code}` | Get link metadata and click count | `200`, `404` |
| `GET` | `/health` | Liveness health check | `200` |

Interactive API docs (Swagger UI): `http://localhost:8000/docs`

## Design Decisions

### 1. Base62 encoding of database IDs (collision-free)
- Alphabet: `0-9`, `a-z`, `A-Z` (62 symbols per character).
- Capacity: **6 characters = `62^6 ≈ 56.8 billion` URLs** (7 characters ≈ 3.5 trillion).
- Each row gets a unique `BIGINT` ID from PostgreSQL. That integer is encoded in Base62 to produce the `short_code`.
- **Why this works:** Unique IDs guarantee unique codes — zero collision probability, so no retry loops or extra uniqueness pre-check queries are needed.
- **Tradeoff to know for interviews:** Sequential IDs produce predictable codes (`1`, `2`, ..., `10`, `11`), which allows enumeration. Alternatives are random Base62 codes with collision-retry on unique-constraint violations, or non-sequential ID obfuscation (e.g., Feistel network / Hashids).

### 2. `302 Found` instead of `301 Moved Permanently`
- `301` is cached permanently by browsers: repeat visits skip our server completely, which lowers server load but **undercounts clicks**.
- `302` makes browsers re-request our service on every click, keeping analytics accurate at the cost of extra redirect traffic. Configurable via `REDIRECT_STATUS_CODE`.

### 3. Indexing for fast redirects
- Redirects are ~100x more frequent than link creations. `short_code` has a **unique B-tree index**, giving `O(log N)` lookups (and uniqueness enforcement at the DB level).

## Getting Started

### Option A — Run everything with Docker (one command)
```bash
docker compose up --build
```
API is live at `http://localhost:8000/docs`.

### Option B — Run API locally (hot reload), PostgreSQL in Docker
```bash
# 1. Start PostgreSQL in Docker
docker compose up -d db

# 2. Create virtualenv and install dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

# 3. Run the API
uvicorn app.main:app --reload
```

## Running Tests
Tests run against a real PostgreSQL instance (creates and drops an isolated `scaleurl_test` database):
```bash
docker compose up -d db
source .venv/bin/activate
pytest -v
```

## Build Milestones
- [x] **M1:** Core shortening API, Base62 encoding, PostgreSQL persistence, click counting, Pytest suite, Docker Compose, GitHub Actions CI
- [ ] **M2:** Redis cache-aside caching + distributed rate limiting (token bucket via Redis) + custom aliases + link expiration
- [ ] **M3:** Async click analytics via message queue (decoupled redirect hot path from analytics writes)
- [ ] **M4:** Alembic migrations, React analytics dashboard, `k6` load testing benchmarks, cloud deployment
