"""Small process-local TTL cache for frequently-read group settings.

PostgreSQL remains the source of truth. Cached values are short-lived and are
invalidated immediately after writes made by the corresponding plugin.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any, Hashable


class AsyncTTLCache:
    def __init__(self) -> None:
        self._values: dict[Hashable, tuple[float, Any]] = {}
        self._locks: dict[Hashable, asyncio.Lock] = {}

    async def get_or_load(
        self,
        key: Hashable,
        loader: Callable[[], Awaitable[Any]],
        ttl: float = 5.0,
    ) -> Any:
        now = time.monotonic()
        cached = self._values.get(key)
        if cached is not None and cached[0] > now:
            return cached[1]
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            now = time.monotonic()
            cached = self._values.get(key)
            if cached is not None and cached[0] > now:
                return cached[1]
            value = await loader()
            self._values[key] = (time.monotonic() + max(0.1, ttl), value)
            return value

    def invalidate(self, key: Hashable) -> None:
        self._values.pop(key, None)

    def clear(self) -> None:
        self._values.clear()
        self._locks.clear()
