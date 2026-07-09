"""
production_engine/queue/memory_queue.py
=========================================
In-memory job queue backed by asyncio.Queue.

Fast but volatile: all state is lost on process restart.
Use only for development/testing or small batches where crash recovery
is not required.

For production (7M records), use SqliteQueue instead.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Dict, List, Optional, Set

from .base import JobQueue


class MemoryQueue(JobQueue):
    """
    asyncio.Queue-backed in-memory job queue.

    State:
        _queue:       asyncio.Queue of pending row_ids
        _pending:     Set of row_ids currently in queue (for deduplication)
        _in_progress: Set of row_ids currently being processed
        _dead_letter: Set of row_ids permanently failed
        _retry_counts: Dict[row_id → attempt count]
    """

    def __init__(self, max_retries: int = 3) -> None:
        self._queue: asyncio.Queue[int] = asyncio.Queue()
        self._pending: Set[int] = set()
        self._in_progress: Set[int] = set()
        self._dead_letter: Set[int] = set()
        self._retry_counts: Dict[int, int] = defaultdict(int)
        self._max_retries = max_retries
        self._lock = asyncio.Lock()

    async def enqueue_many(self, row_ids: List[int]) -> int:
        count = 0
        async with self._lock:
            for row_id in row_ids:
                # Skip if already pending, in-progress, or dead-lettered
                if row_id in self._pending or \
                   row_id in self._in_progress or \
                   row_id in self._dead_letter:
                    continue
                self._pending.add(row_id)
                await self._queue.put(row_id)
                count += 1
        return count

    async def dequeue(self) -> Optional[int]:
        try:
            row_id = self._queue.get_nowait()
            async with self._lock:
                self._pending.discard(row_id)
                self._in_progress.add(row_id)
            return row_id
        except asyncio.QueueEmpty:
            return None

    async def ack(self, row_id: int) -> None:
        async with self._lock:
            self._in_progress.discard(row_id)
            self._retry_counts.pop(row_id, None)

    async def nack(self, row_id: int, reason: str = "") -> None:
        async with self._lock:
            self._in_progress.discard(row_id)
            self._retry_counts[row_id] += 1
            if self._retry_counts[row_id] >= self._max_retries:
                # Move to dead letter
                self._dead_letter.add(row_id)
                self._retry_counts.pop(row_id, None)
            else:
                # Re-queue for retry
                self._pending.add(row_id)
                await self._queue.put(row_id)

    async def dead_letter(self, row_id: int, reason: str = "") -> None:
        async with self._lock:
            self._in_progress.discard(row_id)
            self._pending.discard(row_id)
            self._dead_letter.add(row_id)
            self._retry_counts.pop(row_id, None)

    async def size(self) -> int:
        return self._queue.qsize()

    async def in_progress_count(self) -> int:
        async with self._lock:
            return len(self._in_progress)

    async def dead_letter_count(self) -> int:
        async with self._lock:
            return len(self._dead_letter)

    async def is_empty(self) -> bool:
        async with self._lock:
            return self._queue.empty() and len(self._in_progress) == 0

    async def requeue_dead_letters(self, max_count: int = 0) -> int:
        count = 0
        async with self._lock:
            items = list(self._dead_letter)
            if max_count:
                items = items[:max_count]
            for row_id in items:
                self._dead_letter.discard(row_id)
                self._pending.add(row_id)
                await self._queue.put(row_id)
                count += 1
        return count
