"""Async HTTP/1.1 keep-alive load benchmark for ScaleURL redirects (stdlib only).

Uses a fixed pool of persistent TCP connections (closed-loop load, like `wrk`/`k6`)
so client-side task creation overhead doesn't distort server throughput numbers.

Usage:
    python scripts/benchmark.py --requests 20000 --concurrency 50
"""

import argparse
import asyncio
import time
from urllib.parse import urlparse


async def run_benchmark(base_url: str, total_requests: int, concurrency: int) -> None:
    parsed = urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 80

    reader0, writer0 = await asyncio.open_connection(host, port)

    async def http_request(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, raw: bytes) -> tuple[int, float]:
        t0 = time.perf_counter()
        writer.write(raw)
        await writer.drain()

        head = b""
        while b"\r\n\r\n" not in head:
            chunk = await reader.read(65536)
            if not chunk:
                raise ConnectionError("Server closed connection mid-response")
            head += chunk
        header_blob, _, body = head.partition(b"\r\n\r\n")
        lines = header_blob.split(b"\r\n")
        status = int(lines[0].split(b" ")[1])
        content_length = 0
        for line in lines[1:]:
            if line.lower().startswith(b"content-length:"):
                content_length = int(line.split(b":", 1)[1].strip())
        while len(body) < content_length:
            chunk = await reader.read(65536)
            if not chunk:
                break
            body += chunk
        return status, (time.perf_counter() - t0) * 1000

    # Create a benchmark link via POST (uses a separate short-lived connection)
    post_body = b'{"url": "https://example.com/benchmark-target"}'
    post_raw = (
        f"POST /api/v1/links HTTP/1.1\r\nHost: {host}:{port}\r\nContent-Type: application/json\r\n"
        f"Content-Length: {len(post_body)}\r\nConnection: close\r\n\r\n"
    ).encode() + post_body
    # Read full POST response to extract short_code from JSON
    t0 = time.perf_counter()
    writer0.write(post_raw)
    await writer0.drain()
    resp_bytes = await reader0.read()
    writer0.close()
    body_text = resp_bytes.decode("utf-8", errors="replace")
    import json
    code = json.loads(body_text[body_text.index("{"):])["short_code"]

    req = f"GET /{code} HTTP/1.1\r\nHost: {host}\r\nConnection: keep-alive\r\n\r\n".encode()

    # Open `concurrency` persistent keep-alive connections
    pairs = await asyncio.gather(*[asyncio.open_connection(host, port) for _ in range(concurrency)])
    # Warm up
    for r, w in pairs[:5]:
        st, _ = await http_request(r, w, req)
        assert st == 302, f"Warmup expected 302, got {st}"

    counter = 0
    errors = 0
    latencies: list[float] = []

    async def worker(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        nonlocal counter, errors
        while True:
            counter += 1
            if counter > total_requests:
                return
            try:
                st, ms = await http_request(r, w, req)
                if st != 302:
                    errors += 1
                latencies.append(ms)
            except (ConnectionError, OSError, asyncio.IncompleteReadError):
                errors += 1
                try:
                    new_r, new_w = await asyncio.open_connection(host, port)
                    r, w = new_r, new_w
                except OSError:
                    return

    start = time.perf_counter()
    await asyncio.gather(*(worker(r, w) for r, w in pairs))
    wall_s = time.perf_counter() - start

    for _, w in pairs:
        w.close()

    latencies.sort()

    def pct(p: float) -> float:
        idx = min(len(latencies) - 1, int(len(latencies) * p))
        return latencies[idx]

    print(f"Requests          : {len(latencies)} completed in {wall_s:.3f} s (concurrency={concurrency}, errors={errors})")
    print(f"Throughput        : {len(latencies) / wall_s:.0f} req/s")
    print(f"Latency p50/p95/p99: {pct(0.50):.2f} / {pct(0.95):.2f} / {pct(0.99):.2f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--requests", type=int, default=20_000)
    parser.add_argument("--concurrency", type=int, default=50)
    args = parser.parse_args()
    asyncio.run(run_benchmark(args.base_url, args.requests, args.concurrency))
