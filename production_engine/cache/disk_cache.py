"""
production_engine/cache/disk_cache.py
=======================================
SQLite-backed persistent cache.

Survives process restarts. Used as L2 in the two-level cache system.
The two-level system works transparently:
  - get(): check memory first → then disk → return None
  - set(): write to both memory and disk simultaneously

SQLite is single-writer safe. asyncio.to_thread handles blocking I/O.

Table schema:
    cache_entries(key TEXT PRIMARY KEY, value TEXT, expires_at REAL)
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Optional

from .base import CacheBackend
from .memory_cache import MemoryCache


class DiskCache(CacheBackend):
    """
    Two-level cache: L1 in-memory + L2 SQLite on disk.

    All public methods are async and safe for concurrent coroutines.
    SQLite I/O is offloaded via asyncio.to_thread.
    """

    def __init__(self, db_path: Path, max_memory_entries: int = 50_000) -> None:
        self._db_path = db_path
        self._memory: MemoryCache = MemoryCache(max_size=max_memory_entries)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_db(self) -> None:
        """Creates the SQLite table if it doesn't exist."""
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS cache_entries (
                    key        TEXT PRIMARY KEY,
                    value      TEXT NOT NULL,
                    expires_at REAL NOT NULL DEFAULT 0
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_expires ON cache_entries(expires_at)")
            conn.commit()

    def _db_get(self, key: str) -> Optional[Any]:
        """Blocking SQLite read — run via asyncio.to_thread."""
        with self._connect() as conn:
            now = time.time()
            row = conn.execute(
                "SELECT value, expires_at FROM cache_entries WHERE key = ?", (key,)
            ).fetchone()
            if row is None:
                return None
            value_json, expires_at = row
            if expires_at and now > expires_at:
                conn.execute("DELETE FROM cache_entries WHERE key = ?", (key,))
                conn.commit()
                return None
            return json.loads(value_json)

    def _db_set(self, key: str, value: Any, ttl_seconds: int) -> None:
        """Blocking SQLite write — run via asyncio.to_thread."""
        expires_at = (time.time() + ttl_seconds) if ttl_seconds > 0 else 0.0
        value_json = json.dumps(value, default=str)
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO cache_entries (key, value, expires_at) VALUES (?, ?, ?)",
                (key, value_json, expires_at),
            )
            conn.commit()

    def _db_delete(self, key: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM cache_entries WHERE key = ?", (key,))
            conn.commit()

    def _db_clear(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM cache_entries")
            conn.commit()

    def _db_size(self) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM cache_entries").fetchone()[0]

    def _db_purge_expired(self) -> int:
        now = time.time()
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM cache_entries WHERE expires_at > 0 AND expires_at < ?", (now,)
            )
            conn.commit()
            return cursor.rowcount

    # -------------------------------------------------------------------------
    # Public async interface
    # -------------------------------------------------------------------------

    async def get(self, key: str) -> Optional[Any]:
        # L1: memory
        value = await self._memory.get(key)
        if value is not None:
            return value
        # L2: disk
        value = await asyncio.to_thread(self._db_get, key)
        if value is not None:
            # Warm L1 (use default TTL of 1 hour for L1 warming)
            await self._memory.set(key, value, ttl_seconds=3600)
        return value

    async def set(self, key: str, value: Any, ttl_seconds: int = 0) -> None:
        # Write to both layers simultaneously
        await asyncio.gather(
            self._memory.set(key, value, ttl_seconds),
            asyncio.to_thread(self._db_set, key, value, ttl_seconds),
        )

    async def delete(self, key: str) -> None:
        await asyncio.gather(
            self._memory.delete(key),
            asyncio.to_thread(self._db_delete, key),
        )

    async def clear(self) -> None:
        await asyncio.gather(
            self._memory.clear(),
            asyncio.to_thread(self._db_clear),
        )

    async def size(self) -> int:
        return await asyncio.to_thread(self._db_size)

    async def purge_expired(self) -> int:
        """Remove expired entries from both layers. Returns total removed."""
        mem_removed, disk_removed = await asyncio.gather(
            self._memory.purge_expired(),
            asyncio.to_thread(self._db_purge_expired),
        )
        return mem_removed + disk_removed
