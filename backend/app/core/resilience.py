import asyncio
import random
import time
from typing import Any, Callable, Coroutine
import httpx


class RateLimitError(Exception):
    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class TTLCache:
    """Lightweight in-memory TTL cache for external API responses (free-tier friendly)."""

    def __init__(self, default_ttl_seconds: int = 900, max_entries: int = 512):
        self.default_ttl_seconds = default_ttl_seconds
        self.max_entries = max_entries
        self._store: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Any | None:
        item = self._store.get(key)
        if not item:
            return None
        expires_at, value = item
        if time.monotonic() > expires_at:
            self._store.pop(key, None)
            return None
        return value

    def set(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        if len(self._store) >= self.max_entries:
            # Evict oldest entry
            oldest_key = next(iter(self._store))
            self._store.pop(oldest_key, None)
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl_seconds
        self._store[key] = (time.monotonic() + ttl, value)

    def clear(self) -> None:
        self._store.clear()


api_response_cache = TTLCache()


async def request_with_retry(
    fn: Callable[[], Coroutine[Any, Any, httpx.Response]],
    max_retries: int = 2,
    base_delay: float = 0.5,
) -> httpx.Response:
    """
    Execute an HTTPX request coroutine with bounded exponential backoff on
    transient network errors, 5xx responses, and 429 rate limits.
    """
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            resp = await fn()
            if resp.status_code == 429 or (
                resp.status_code == 403 and resp.headers.get("X-RateLimit-Remaining") == "0"
            ):
                retry_after_hdr = resp.headers.get("Retry-After")
                retry_after = float(retry_after_hdr) if retry_after_hdr and retry_after_hdr.isdigit() else None
                if attempt == max_retries:
                    raise RateLimitError(
                        f"Upstream API rate limit reached (HTTP {resp.status_code}).",
                        retry_after=retry_after,
                    )
                delay = min(retry_after or (base_delay * (2**attempt)), 3.0)
                await asyncio.sleep(delay + random.uniform(0, 0.2))
                continue

            if resp.status_code >= 500 and attempt < max_retries:
                await asyncio.sleep(base_delay * (2**attempt))
                continue

            return resp
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            if attempt == max_retries:
                raise
            await asyncio.sleep(base_delay * (2**attempt))

    if last_exc:
        raise last_exc
    raise RuntimeError("Unexpected retry loop termination.")
