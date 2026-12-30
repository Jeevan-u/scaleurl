# ScaleURL — High-Throughput URL Shortener & Analytics

[![CI](https://github.com/Jeevan-u/scaleurl/actions/workflows/ci.yml/badge.svg)](https://github.com/Jeevan-u/scaleurl/actions/workflows/ci.yml)

A URL shortener and click-analytics backend built with **FastAPI, PostgreSQL, Redis, SQLAlchemy, Alembic, and Docker**. Built around four classic backend scalability problems: read-heavy caching, atomic distributed rate limiting, decoupling analytics writes from the redirect hot path, and idempotent stream consumption.

## Measured Results (Local Benchmarks)

Measured with `scripts/benchmark.py` (20,000 HTTP/1.1 keep-alive requests, concurrency 50, analytics worker running concurrently):

| Metric | Cache disabled (PostgreSQL) | Cache enabled (Redis) | Improvement |
|---|---:|---:|---|
| Redirect throughput | 1,536 req/s | **3,609 req/s** | **2.35×** |
| p50 latency | 29.39 ms | **13.40 ms** | **54% lower** |
| p95 latency | 52.53 ms | **17.69 ms** | **66% lower** |
| p99 latency | 94.28 ms | **35.70 ms** | **62% lower** |

- Analytics worker persists click events at **~20,000 events/s** (batch size 1,000, one transaction per batch) with **idempotent, exactly-once accounting** (`click_count` equals `click_events` row count).
- Full reproduction details and environment specs: [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md).
- Test suite: **24 automated tests** against real PostgreSQL 16 + Redis 7 (migrations, caching, negative caching, expiry, token bucket, idempotency, API contracts).

## Architecture

```mermaid
flowchart LR
    Client[Client / Browser] -->|POST /api/v1/links| API[FastAPI API]
    Client -->|GET /code| API
    API <-->|Cache-aside GET / SETEX| Redis[(Redis)]
    API -->|Token bucket Lua EVAL| Redis
    API -->|Miss / write only| PG[(PostgreSQL 16)]
    API -->|XADD click event| Redis
    Redis -->|XREADGROUP / XAUTOCLAIM| Worker[Background Analytics Worker]
    Worker -->|Batched idempotent INSERT + UPDATE in 1 TX| PG
```

## API Endpoints

| Method | Path | Description | Status Codes |
|---|---|---|---|
| `POST` | `/api/v1/links` | Create short link. Body: `{"url": "https://...", "custom_code": "my-alias" (optional), "expires_in_hours": 24 (optional)}` | `201`, `400` (reserved alias), `409` (alias taken), `422` (invalid input), `429` (rate limited) |
| `GET` | `/{code}` | Redirect to destination and asynchronously record a click | `302`, `404` (not found), `410` (expired) |
| `GET` | `/api/v1/links/{code}` | Get link metadata and current click count | `200`, `404` |
| `GET` | `/api/v1/links/{code}/analytics` | Total clicks + 10 most recent click timestamps | `200`, `404` |
| `GET` | `/health` | Liveness check | `200` |

Interactive Swagger docs: `http://localhost:8000/docs`

## Design Decisions & Tradeoffs

### 1. Short-code generation: Base62 of database ID, with collision-safe custom aliases
- Base62 (`0–9`, `a–z`, `A–Z`) packs **56.8 billion** combinations into 6 characters and **3.52 trillion** into 7. Base64 is avoided because `+` and `/` require URL escaping.
- Auto-generated links insert a row, `flush()` to get the unique `BIGINT` `id` from Postgres's sequence, encode that ID in Base62, and `commit()` once — atomic, zero collision probability from sequence IDs.
- **Tradeoff:** Base62-encoded sequential IDs are enumerable (`1`, `2`, `10`, ...). For unguessable public links, switch to `random_code(6)` with unique-index retry.
- **Custom aliases** check a reserved-word set (`api`, `health`, `docs`, ...) and rely on the **unique B-tree index + `IntegrityError` handling** to prevent race conditions where two concurrent requests both see an alias as free. Also handles collision with a custom alias that happens to equal another link's Base62 ID.

### 2. `302 Found` instead of `301 Moved Permanently`
- `301` is cached permanently by the browser, so repeat visits bypass our servers completely — great for bandwidth, terrible for click analytics.
- `302` guarantees every click hits ScaleURL so analytics are counted. Configurable via `REDIRECT_STATUS_CODE`.

### 3. Redis Cache-Aside with TTL jitter, negative caching, and expiry awareness
- **Pattern:** on redirect, check Redis → on miss, query PostgreSQL, `SETEX` with a TTL, return result. Database remains the source of truth.
- **Cache stampede protection:** TTL has +0–10% random **jitter** so popular keys cached together don't all expire at the same millisecond.
- **Cache penetration protection (negative caching):** non-existent codes are cached briefly (`__NULL__`, 30s TTL) so bots hammering random invalid codes don't hammer Postgres. Short TTL bounds memory and limits how long a newly created code could be masked.
- **Expiry correctness:** cached entries store the link's `expires_at` timestamp. Even on a cache hit, an expired link returns **`410 Gone`**, never a stale redirect; Redis TTL is also capped at the link's remaining lifetime.
- **Graceful degradation:** if Redis is unreachable, cache calls catch `RedisError` and behave like a cache miss — redirects keep working via PostgreSQL, and clicks fall back to synchronous DB writes.

### 4. Atomic Token-Bucket Rate Limiting in Redis (Lua)
- Implemented with a **Lua script (`EVAL`)** so read-modify-write of token count and last-refill timestamp executes **atomically** in Redis. Two concurrent API instances cannot both spend the same token.
- Configured per client IP (`rate_limit_capacity`, `rate_limit_refill_per_sec`). Rejected requests receive **HTTP 429** with a **`Retry-After`** header computed from time until next token refill.
- Runs before request body DB work on `POST /api/v1/links` to protect the database from write floods.

### 5. Asynchronous Analytics via Redis Streams + Idempotent Batch Worker
- **Why decouple?** Redirects are latency-sensitive and read-heavy; click logging is a write-heavy side effect. Doing 2 synchronous DB writes on every redirect couples redirect latency to DB write throughput.
- **Stream + Consumer Group:** redirects `XADD` to `scaleurl:clicks`. Workers read with `XREADGROUP` in a consumer group so multiple worker replicas share the load without duplicating work.
- **Crash recovery (`XAUTOCLAIM`):** if a worker crashes after reading messages but before acknowledging them, those messages stay in the Pending Entries List (PEL). Surviving workers claim idle pending entries with `XAUTOCLAIM` and reprocess them.
- **Idempotency (why ACK after commit is still safe):** ACK-after-commit gives *at-least-once* delivery — a crash between `commit()` and `XACK` causes redelivery. To prevent double-counting clicks on redelivery, each `click_events` row stores the Redis Stream `msg_id` in a `UNIQUE` column. The worker inserts with PostgreSQL's **`ON CONFLICT (event_id) DO NOTHING ... RETURNING short_code`**, aggregates counts **only for rows actually inserted**, and updates `links.click_count` by those exact deltas — all **in a single transaction**. Result: redelivered batches are no-ops and `SUM(click_count)` always equals `COUNT(click_events)`.
- **Batching:** inserting a whole batch in one transaction instead of per-row commits raised worker throughput from hundreds of events/s to ~20,000 events/s locally.

### 6. Schema Migrations with Alembic
- Schema changes are versioned in `alembic/versions/` instead of ad-hoc `create_all`. Container startup runs `alembic upgrade head` before serving traffic.

## Quick Start

### Option A — Everything in Docker (Postgres + Redis + API + Worker)
```bash
docker compose up --build
```
API is live at `http://localhost:8000/docs`. Verify:
```bash
curl -X POST http://localhost:8000/api/v1/links \
  -H "Content-Type: application/json" \
  -d '{"url": "https://github.com/Jeevan-u", "custom_code": "mygh", "expires_in_hours": 24}'
curl -I http://localhost:8000/mygh        # -> HTTP/1.1 302 Found
curl http://localhost:8000/api/v1/links/mygh/analytics
```

### Option B — Local Python + Docker infra (hot reload)
```bash
docker compose up -d db redis
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:app --reload            # Terminal 1
python -m app.worker                    # Terminal 2 (optional: runs click analytics worker)
```

## Running Tests & Benchmarks

```bash
docker compose up -d db redis
source .venv/bin/activate
pytest -v                               # creates/drops isolated scaleurl_test DB + Redis DB 15

python scripts/benchmark.py --requests 20000 --concurrency 50
```

## Project Layout
```
app/
  main.py          FastAPI app + route registration order
  config.py        Pydantic Settings (env-configurable)
  models.py        SQLAlchemy ORM: Link, ClickEvent
  schemas.py       Request/response validation schemas
  shortener.py     Base62 encode/decode + random code generator
  cache.py         Cache-aside, negative caching, TTL jitter, expiry checks
  rate_limit.py    Lua token-bucket script + FastAPI dependency
  analytics.py     Redis Streams producer, idempotent batch persistence, worker loop
  worker.py        Worker entrypoint (`python -m app.worker`)
  routers/links.py REST + redirect endpoints
alembic/           Versioned schema migrations
scripts/           Async HTTP load benchmark (stdlib only)
tests/             Pytest integration + unit suite
```
