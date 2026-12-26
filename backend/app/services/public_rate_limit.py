"""In-memory per-IP sliding-window rate limiter for anonymous public read APIs.

Authenticated callers bypass this limiter. Protects public read-only discovery
endpoints (curated events, food discounts, map explorer) against anonymous
scraping bursts without introducing external infrastructure dependencies.
"""
from collections import defaultdict, deque
import os
import threading
import time

from fastapi import HTTPException, Request

DEFAULT_PUBLIC_RPM = 60
WINDOW_SECONDS = 60.0
MAX_TRACKED_KEYS = 4096

_lock = threading.Lock()
_buckets: dict[str, deque[float]] = defaultdict(deque)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").strip()
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first[:64]
    client = getattr(request, "client", None)
    host = getattr(client, "host", None) if client else None
    return str(host or "unknown")[:64]


def _limit_per_minute() -> int:
    raw = os.environ.get("PUBLIC_API_RATE_LIMIT_PER_MIN", "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return DEFAULT_PUBLIC_RPM


def reset_public_rate_limiter() -> None:
    with _lock:
        _buckets.clear()


def _prune_buckets_locked(cutoff: float, max_keys: int) -> None:
    if len(_buckets) < max_keys:
        return
    expired = [k for k, q in _buckets.items() if not q or q[-1] <= cutoff]
    for k in expired:
        del _buckets[k]
    while len(_buckets) >= max_keys:
        oldest_key = next(iter(_buckets))
        del _buckets[oldest_key]


def enforce_public_rate_limit(request: Request | None, *, bucket_name: str = "public") -> None:
    if request is None:
        return
    limit = _limit_per_minute()
    now = time.monotonic()
    cutoff = now - WINDOW_SECONDS
    key = f"{bucket_name}:{_client_ip(request)}"

    with _lock:
        if key not in _buckets:
            _prune_buckets_locked(cutoff, MAX_TRACKED_KEYS)
        q = _buckets[key]
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= limit:
            retry_after = max(1, int(WINDOW_SECONDS - (now - q[0])))
            raise HTTPException(
                status_code=429,
                detail="Too many requests; please retry shortly or sign in",
                headers={"Retry-After": str(retry_after)},
            )
        q.append(now)
