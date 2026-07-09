"""
production_engine/cache/base.py
================================
Abstract base class for all cache implementations.

Cache keys are always strings. Values are always JSON-serialisable dicts
or strings. TTL is in seconds.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Optional


class CacheBackend(ABC):
    """
    Abstract cache interface.

    All implementations must be safe to call from async context
    (use asyncio.to_thread for blocking I/O).
    """

    @abstractmethod
    async def get(self, key: str) -> Optional[Any]:
        """
        Retrieve a value by key.

        Returns:
            The cached value, or None if the key is missing or expired.
        """
        ...

    @abstractmethod
    async def set(self, key: str, value: Any, ttl_seconds: int) -> None:
        """
        Store a value with a TTL.

        Args:
            key:         Cache key (string).
            value:       JSON-serialisable value.
            ttl_seconds: Seconds until the entry expires. 0 = no expiry.
        """
        ...

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Remove a single key from the cache."""
        ...

    @abstractmethod
    async def clear(self) -> None:
        """Remove all entries from the cache."""
        ...

    @abstractmethod
    async def size(self) -> int:
        """Return the number of entries currently in the cache."""
        ...

    async def get_or_set(
        self,
        key: str,
        factory,   # Callable[[], Awaitable[Any]]
        ttl_seconds: int,
    ) -> Any:
        """
        Get-or-set pattern: returns cached value if available,
        otherwise calls factory(), stores the result, and returns it.

        Args:
            key:         Cache key.
            factory:     Async callable that produces the value on cache miss.
            ttl_seconds: TTL for the stored value.
        """
        cached = await self.get(key)
        if cached is not None:
            return cached
        value = await factory()
        if value is not None:
            await self.set(key, value, ttl_seconds)
        return value
