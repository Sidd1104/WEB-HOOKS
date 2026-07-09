"""
production_engine/cache/memory_cache.py
========================================
In-process TTL cache backed by a Python dict.

Fast (no I/O) but volatile — cleared on process restart.
Used as the L1 layer in the two-level cache system.

Thread safety: Uses asyncio.Lock (not threading.Lock) since this is an
async codebase. Safe for concurrent coroutines within a single event loop.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, Optional, Tuple

from .base import CacheBackend


class MemoryCache(CacheBackend):
    """
    In-memory LRU-style cache with per-entry TTL.

    Storage: dict[key → (value, expires_at)]
    expires_at of 0 means no expiry.
    """

    def __init__(self, max_size: int = 50_000) -> None:
        """
        Args:
            max_size: Maximum number of entries before LRU eviction.
                      Default: 50,000 entries (~200MB for typical values).
        """
        self._store: Dict[str, Tuple[Any, float]] = {}
        self._max_size = max_size
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> Optional[Any]:
        async with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            value, expires_at = entry
            if expires_at and time.monotonic() > expires_at:
                del self._store[key]
                return None
            return value

    async def set(self, key: str, value: Any, ttl_seconds: int = 0) -> None:
        async with self._lock:
            # Evict oldest entries if at capacity (simple FIFO for now)
            if len(self._store) >= self._max_size and key not in self._store:
                # Remove the first 10% of entries
                evict_count = max(1, self._max_size // 10)
                keys_to_evict = list(self._store.keys())[:evict_count]
                for k in keys_to_evict:
                    del self._store[k]

            expires_at = (time.monotonic() + ttl_seconds) if ttl_seconds > 0 else 0.0
            self._store[key] = (value, expires_at)

    async def delete(self, key: str) -> None:
        async with self._lock:
            self._store.pop(key, None)

    async def clear(self) -> None:
        async with self._lock:
            self._store.clear()

    async def size(self) -> int:
        async with self._lock:
            return len(self._store)

    async def purge_expired(self) -> int:
        """Remove all expired entries. Returns count removed."""
        now = time.monotonic()
        async with self._lock:
            expired = [
                k for k, (_, exp) in self._store.items()
                if exp and now > exp
            ]
            for k in expired:
                del self._store[k]
            return len(expired)
