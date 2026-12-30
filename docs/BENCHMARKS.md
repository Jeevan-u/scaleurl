# ScaleURL Load & Worker Benchmarks

All numbers below are **measured locally on a real running system** (not estimates).
Reproduce them with the commands at the bottom.

## Test Environment
- **Machine:** MacBook Pro (Apple Silicon, 8 CPU cores), macOS, Docker Desktop 29.8
- **Runtime:** Python 3.13, FastAPI, SQLAlchemy 2, PostgreSQL 16 (Docker), Redis 7 (Docker)
- **Load generator:** `scripts/benchmark.py` — stdlib-only `asyncio` HTTP/1.1 keep-alive client with a fixed pool of persistent TCP connections (closed-loop concurrency, zero per-request task creation, verifies HTTP 302 on every response)
- **Analytics worker:** running concurrently during redirect benchmarks (`python -m app.worker`)
- **Workload:** 20,000 sequential `GET /{code}` requests at concurrency = 50 against a single hot link. Each request is a full HTTP redirect plus a click event.

## 1. Redirect Hot Path: PostgreSQL vs Redis Cache-Aside

| Configuration | Requests | Wall time | Throughput | p50 latency | p95 latency | p99 latency | Errors |
|---|---:|---:|---:|---:|---:|---:|---:|
| `CACHE_ENABLED=false` (Postgres on every redirect) | 20,000 | 13.021 s | **1,536 req/s** | 29.39 ms | 52.53 ms | 94.28 ms | 0 |
| `CACHE_ENABLED=true` (Redis cache-aside) | 20,000 | 5.542 s | **3,609 req/s** | 13.40 ms | 17.69 ms | 35.70 ms | 0 |

**Observed impact of Redis cache-aside on this setup:**
- **2.35× higher redirect throughput** (1,536 → 3,609 req/s)
- **54% lower median (p50) latency** (29.39 ms → 13.40 ms)
- **66% lower p95 latency** (52.53 ms → 17.69 ms)

*Why the gap?* With caching disabled, every redirect performs a synchronous SQL `SELECT` through a pooled connection and holds a thread in FastAPI's threadpool while Postgres responds. With caching enabled, only the first request touches Postgres; subsequent requests resolve the destination from Redis and publish a tiny `XADD` event (~0.12 ms locally) without querying Postgres.

## 2. Asynchronous Analytics Pipeline

Measured on 20,000 click events (background worker persisting into PostgreSQL in one Docker container while Python runs on the host):

| Stage | Measured result |
|---|---|
| Producer publish (`XADD` from redirect) | ~8,708 events/s enqueue rate |
| Worker persistence (`batch_size=1000`, single TX per batch + idempotent insert) | **20,037 events/s** (20,000 events in 1.00 s) |
| Accounting consistency after batch + redelivery tests | `SUM(links.click_count) == COUNT(click_events)` (exact match, 0 lost, 0 double-counted) |

## Reproducing

```bash
docker compose up -d db redis
alembic upgrade head

# Terminal 1 — analytics worker
python -m app.worker

# Terminal 2 — run API and benchmark twice (toggle CACHE_ENABLED)
CACHE_ENABLED=false uvicorn app.main:app --port 8000
python scripts/benchmark.py --requests 20000 --concurrency 50

CACHE_ENABLED=true uvicorn app.main:app --port 8000
python scripts/benchmark.py --requests 20000 --concurrency 50
```

> Note: Loopback benchmarks measure this machine and Docker Desktop's network stack, not internet-facing cloud capacity. Numbers vary with CPU cores, worker count, and network hop latency.
