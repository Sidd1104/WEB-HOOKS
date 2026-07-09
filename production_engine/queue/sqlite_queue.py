"""
production_engine/queue/sqlite_queue.py
=========================================
Persistent SQLite-backed job queue.

Crash-safe: all state survives process restarts. On startup, any jobs
that were "in_progress" when the process died are automatically re-queued.

This is the default production queue for the Contact Enrichment Engine.

Table schema:
    jobs(
        row_id      INTEGER PRIMARY KEY,
        status      TEXT,   -- pending | in_progress | done | dead_letter
        retry_count INTEGER DEFAULT 0,
        reason      TEXT,   -- failure reason for dead_letter items
        enqueued_at REAL,
        updated_at  REAL
    )

Status transitions:
    [not exists] → pending    (enqueue_many)
    pending      → in_progress (dequeue)
    in_progress  → done       (ack)
    in_progress  → pending    (nack, retry_count < max)
    in_progress  → dead_letter (nack, retry_count >= max  OR  dead_letter())
    dead_letter  → pending    (requeue_dead_letters)
"""

from __future__ import annotations

import asyncio
import sqlite3
import time
from pathlib import Path
from typing import List, Optional

from .base import JobQueue


class SqliteQueue(JobQueue):
    """
    SQLite-backed persistent job queue.

    All state is stored in a SQLite database file. On startup, any jobs
    left in the 'in_progress' state (from a previous crashed run) are
    automatically moved back to 'pending'.

    All public methods are async. Blocking SQLite I/O is offloaded with
    asyncio.to_thread. A single asyncio.Lock serialises concurrent writes.
    """

    def __init__(self, db_path: Path, max_retries: int = 3) -> None:
        self._db_path = db_path
        self._max_retries = max_retries
        self._lock = asyncio.Lock()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._recover_in_progress()  # Crash recovery on init

    # -------------------------------------------------------------------------
    # Synchronous DB helpers (always called via asyncio.to_thread)
    # -------------------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")   # Write-ahead log for concurrency
        conn.execute("PRAGMA synchronous=NORMAL") # Balance durability vs speed
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    row_id      INTEGER PRIMARY KEY,
                    status      TEXT NOT NULL DEFAULT 'pending',
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    reason      TEXT,
                    enqueued_at REAL NOT NULL,
                    updated_at  REAL NOT NULL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_status ON jobs(status)")
            conn.commit()

    def _recover_in_progress(self) -> int:
        """Move in_progress → pending on startup (crash recovery)."""
        now = time.time()
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE jobs SET status='pending', updated_at=? WHERE status='in_progress'",
                (now,)
            )
            conn.commit()
            return cursor.rowcount

    def _sync_enqueue_many(self, row_ids: List[int]) -> int:
        now = time.time()
        count = 0
        with self._connect() as conn:
            for row_id in row_ids:
                # INSERT OR IGNORE: skip if row_id already exists in any state
                cursor = conn.execute(
                    """INSERT OR IGNORE INTO jobs (row_id, status, enqueued_at, updated_at)
                       VALUES (?, 'pending', ?, ?)""",
                    (row_id, now, now)
                )
                if cursor.rowcount:
                    count += 1
            conn.commit()
        return count

    def _sync_dequeue(self) -> Optional[int]:
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT row_id FROM jobs WHERE status='pending' ORDER BY row_id LIMIT 1"
            ).fetchone()
            if not row:
                return None
            row_id = row[0]
            conn.execute(
                "UPDATE jobs SET status='in_progress', updated_at=? WHERE row_id=?",
                (now, row_id)
            )
            conn.commit()
            return row_id

    def _sync_ack(self, row_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET status='done', updated_at=? WHERE row_id=?",
                (time.time(), row_id)
            )
            conn.commit()

    def _sync_nack(self, row_id: int, reason: str) -> None:
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT retry_count FROM jobs WHERE row_id=?", (row_id,)
            ).fetchone()
            if not row:
                return
            retry_count = row[0] + 1
            if retry_count >= self._max_retries:
                conn.execute(
                    "UPDATE jobs SET status='dead_letter', retry_count=?, reason=?, updated_at=? WHERE row_id=?",
                    (retry_count, reason, now, row_id)
                )
            else:
                conn.execute(
                    "UPDATE jobs SET status='pending', retry_count=?, reason=?, updated_at=? WHERE row_id=?",
                    (retry_count, reason, now, row_id)
                )
            conn.commit()

    def _sync_dead_letter(self, row_id: int, reason: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET status='dead_letter', reason=?, updated_at=? WHERE row_id=?",
                (reason, time.time(), row_id)
            )
            conn.commit()

    def _sync_size(self) -> int:
        with self._connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE status='pending'"
            ).fetchone()[0]

    def _sync_in_progress_count(self) -> int:
        with self._connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE status='in_progress'"
            ).fetchone()[0]

    def _sync_dead_letter_count(self) -> int:
        with self._connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE status='dead_letter'"
            ).fetchone()[0]

    def _sync_is_empty(self) -> bool:
        with self._connect() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE status IN ('pending', 'in_progress')"
            ).fetchone()[0]
            return count == 0

    def _sync_requeue_dead_letters(self, max_count: int) -> int:
        now = time.time()
        with self._connect() as conn:
            if max_count:
                rows = conn.execute(
                    "SELECT row_id FROM jobs WHERE status='dead_letter' LIMIT ?", (max_count,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT row_id FROM jobs WHERE status='dead_letter'"
                ).fetchall()
            if not rows:
                return 0
            row_ids = [r[0] for r in rows]
            conn.execute(
                f"UPDATE jobs SET status='pending', retry_count=0, reason=NULL, updated_at=? "
                f"WHERE row_id IN ({','.join('?' * len(row_ids))})",
                [now] + row_ids
            )
            conn.commit()
            return len(row_ids)

    # -------------------------------------------------------------------------
    # Public async interface
    # -------------------------------------------------------------------------

    async def enqueue_many(self, row_ids: List[int]) -> int:
        async with self._lock:
            return await asyncio.to_thread(self._sync_enqueue_many, row_ids)

    async def dequeue(self) -> Optional[int]:
        async with self._lock:
            return await asyncio.to_thread(self._sync_dequeue)

    async def ack(self, row_id: int) -> None:
        async with self._lock:
            await asyncio.to_thread(self._sync_ack, row_id)

    async def nack(self, row_id: int, reason: str = "") -> None:
        async with self._lock:
            await asyncio.to_thread(self._sync_nack, row_id, reason)

    async def dead_letter(self, row_id: int, reason: str = "") -> None:
        async with self._lock:
            await asyncio.to_thread(self._sync_dead_letter, row_id, reason)

    async def size(self) -> int:
        return await asyncio.to_thread(self._sync_size)

    async def in_progress_count(self) -> int:
        return await asyncio.to_thread(self._sync_in_progress_count)

    async def dead_letter_count(self) -> int:
        return await asyncio.to_thread(self._sync_dead_letter_count)

    async def is_empty(self) -> bool:
        return await asyncio.to_thread(self._sync_is_empty)

    async def requeue_dead_letters(self, max_count: int = 0) -> int:
        async with self._lock:
            return await asyncio.to_thread(self._sync_requeue_dead_letters, max_count)
