"""Asynchronous click analytics using Redis Streams + a background worker consumer group.

Design highlights:
  - Redirects stay on a fast hot path: they publish a tiny event to Redis Streams and return.
  - Workers read via a consumer group (XREADGROUP), write to Postgres in BATCHES (one transaction
    per batch instead of one per click), and ACK only after the DB commit succeeds.
  - Delivery is at-least-once, but processing is IDEMPOTENT: each ClickEvent stores the Redis
    Stream entry ID with a unique constraint. `ON CONFLICT (event_id) DO NOTHING RETURNING short_code`
    returns only newly-inserted rows, so click_count is incremented only for events never seen before —
    even if a worker crashes after DB commit and before XACK.
"""

import logging
import os
import socket
import time
from collections import Counter
from datetime import datetime, timezone
from uuid import uuid4

import redis as redis_lib
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy import update

from app.database import SessionLocal
from app.models import ClickEvent, Link
from app.redis_client import get_redis

logger = logging.getLogger("scaleurl.analytics")

STREAM_NAME = "scaleurl:clicks"
GROUP_NAME = "analytics-workers"
STREAM_MAXLEN = 100_000


def publish_click(code: str) -> None:
    """Enqueue a click event; if Redis is down, fall back to synchronous DB persistence."""
    try:
        get_redis().xadd(
            STREAM_NAME,
            {"code": code, "ts": str(time.time())},
            maxlen=STREAM_MAXLEN,
            approximate=True,
        )
    except redis_lib.RedisError:
        _persist_batch([(f"sync-{uuid4().hex}", {"code": code, "ts": str(time.time())})])


def ensure_consumer_group(redis_client: redis_lib.Redis) -> None:
    try:
        redis_client.xgroup_create(STREAM_NAME, GROUP_NAME, id="0", mkstream=True)
    except redis_lib.ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


def _persist_batch(entries: list[tuple[str, dict]]) -> int:
    """Insert a batch of click events atomically and return how many were newly applied.

    Duplicate event_ids are skipped by Postgres ON CONFLICT DO NOTHING, so redelivered
    messages never double-count link.click_count.
    """
    if not entries:
        return 0

    rows = [
        {
            "event_id": msg_id,
            "short_code": fields["code"],
            "clicked_at": datetime.fromtimestamp(float(fields.get("ts", time.time())), tz=timezone.utc),
        }
        for msg_id, fields in entries
    ]

    with SessionLocal() as session:
        inserted_codes = (
            session.execute(
                pg_insert(ClickEvent)
                .values(rows)
                .on_conflict_do_nothing(index_elements=["event_id"])
                .returning(ClickEvent.short_code)
            )
            .scalars()
            .all()
        )
        counts = Counter(inserted_codes)
        for code, delta in counts.items():
            session.execute(
                update(Link)
                .where(Link.short_code == code)
                .values(click_count=Link.click_count + delta)
            )
        session.commit()
    return len(inserted_codes)


def process_pending_once(
    consumer_name: str = "worker-1",
    batch_size: int = 200,
    block_ms: int = 100,
    min_idle_ms: int = 0,
) -> int:
    """Read a batch of click events (stale pending first, then new), persist in one TX, and ACK.

    Uses XAUTOCLAIM to reclaim pending entries (including those left behind by a crashed consumer).
    Returns the number of newly persisted clicks in this batch.
    """
    r = get_redis()
    ensure_consumer_group(r)

    _, claimed, _ = r.xautoclaim(
        STREAM_NAME, GROUP_NAME, consumer_name, min_idle_time=min_idle_ms, start_id="0-0", count=batch_size
    )
    entries: list[tuple[str, dict]] = list(claimed or [])

    if not entries:
        # Note: omit BLOCK for non-blocking reads; Redis treats BLOCK 0 as "block forever".
        messages = r.xreadgroup(
            GROUP_NAME,
            consumer_name,
            {STREAM_NAME: ">"},
            count=batch_size,
            block=block_ms if block_ms and block_ms > 0 else None,
        )
        for _stream, msgs in messages or []:
            entries.extend(msgs)

    if not entries:
        return 0

    msg_ids = [msg_id for msg_id, _ in entries]
    try:
        inserted = _persist_batch(entries)
        # ACK only after commit. Safe to ACK duplicates too (they are already durably in Postgres).
        r.xack(STREAM_NAME, GROUP_NAME, *msg_ids)
        return inserted
    except Exception:
        logger.exception("Batch persist failed; leaving %d messages pending for retry", len(entries))
        return 0


def run_worker_forever() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    consumer_name = f"{socket.gethostname()}-{os.getpid()}"
    logger.info("Starting analytics worker %s", consumer_name)

    while True:
        try:
            process_pending_once(consumer_name=consumer_name, batch_size=500, block_ms=2000)
        except redis_lib.RedisError as exc:
            logger.warning("Redis unavailable (%s); retrying in 2s", exc)
            time.sleep(2)
        except Exception:
            logger.exception("Unexpected worker error; retrying in 2s")
            time.sleep(2)


if __name__ == "__main__":
    run_worker_forever()
