"""Per-visitor rate limits and the daily cap on hosted-model plans (public mode).

Usage:
    plans = RateLimiter(burst=10, per_minute=1)
    ok, wait_s = plans.allow(client_ip(request, header))
    budget = HostedBudget(lambda: cache_dir() / "hosted-usage.json")
    if not budget.take(cap): ...   # today's hosted plans are used up
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path


class RateLimiter:
    """A token bucket per client: `burst` requests at once, refilled at `per_minute`.
    A client is forgotten (its IP dropped from memory) once its bucket is full again."""

    PRUNE_EVERY_S = 60

    def __init__(self, burst: int, per_minute: float, max_clients: int = 10_000):
        self.burst = float(burst)
        self.rate = per_minute / 60.0
        self.max_clients = max_clients
        self._buckets: dict[str, tuple[float, float]] = {}   # client -> (tokens, when)
        self._lock = threading.Lock()
        self._pruned = time.monotonic()

    def allow(self, client: str) -> tuple[bool, int]:
        """(allowed, seconds to wait before the next request would be allowed)."""
        now = time.monotonic()
        with self._lock:
            tokens, then = self._buckets.get(client, (self.burst, now))
            tokens = min(self.burst, tokens + (now - then) * self.rate)
            allowed = tokens >= 1
            self._buckets[client] = (tokens - 1 if allowed else tokens, now)
            if len(self._buckets) > self.max_clients or now - self._pruned > self.PRUNE_EVERY_S:
                self._forget_idle(now)
                self._pruned = now
        return allowed, 0 if allowed else int((1 - tokens) / self.rate) + 1

    def _forget_idle(self, now: float) -> None:
        full = [c for c, (tokens, then) in self._buckets.items()
                if tokens + (now - then) * self.rate >= self.burst]
        for c in full:
            del self._buckets[c]

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


def client_ip(request, header: str | None) -> str:
    """The visitor's IP: from the host proxy's header when one is configured (only trust a
    header your proxy sets), else the connecting address."""
    if header:
        value = request.headers.get(header, "")
        if value:
            return value.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class HostedBudget:
    """Counts hosted-model plans per UTC day in a small JSON file, so the cap holds across restarts."""

    def __init__(self, path: Callable[[], Path]):
        self._path = path
        self._lock = threading.Lock()

    def _today(self) -> str:
        return datetime.now(timezone.utc).date().isoformat()

    def _read(self) -> dict:
        try:
            return json.loads(self._path().read_text())
        except (OSError, ValueError):
            return {}

    def used(self) -> int:
        data = self._read()
        return int(data.get("count", 0)) if data.get("day") == self._today() else 0

    def take(self, cap: int) -> bool:
        """Use one of today's plans; False when today's cap is reached."""
        with self._lock:
            count = self.used()
            if count >= cap:
                return False
            path = self._path()
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps({"day": self._today(), "count": count + 1}))
            os.replace(tmp, path)
            return True
