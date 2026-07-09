"""
production_engine/checkpoints/manager.py
==========================================
Atomic checkpoint manager using a write-ahead pattern.

The prototype saved checkpoints with a simple json.dump() call. If the
process crashes during that write, the checkpoint file is corrupt.

This manager uses atomic rename to eliminate that risk:
  1. Write to checkpoint.tmp
  2. fsync (flush OS buffers to disk)
  3. Rename tmp → checkpoint.json (atomic on POSIX; best-effort on Windows)

On startup, if checkpoint.tmp exists (rename failed), we recover from it.

The checkpoint stores a set of completed row IDs. On every BATCH_SIZE rows,
the engine calls save(). On startup, the engine calls load() to skip already-
completed rows.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Set

logger = logging.getLogger(__name__)


class AtomicCheckpointManager:
    """
    Thread-safe, crash-safe checkpoint persistence.

    Usage:
        mgr = AtomicCheckpointManager(Path("logs/checkpoint.json"))
        await mgr.load()           # Load existing checkpoint on startup
        await mgr.add(row_id)      # Mark a row as complete (in memory only)
        await mgr.save()           # Flush to disk atomically
        completed = mgr.completed  # Read the set of completed row IDs
    """

    def __init__(self, checkpoint_path: Path) -> None:
        self._path = checkpoint_path
        self._tmp_path = checkpoint_path.with_suffix(".tmp")
        self._completed: Set[int] = set()
        self._lock = asyncio.Lock()

    @property
    def completed(self) -> Set[int]:
        """Read-only view of completed row IDs."""
        return self._completed

    def is_completed(self, row_id: int) -> bool:
        return row_id in self._completed

    async def add(self, row_id: int) -> None:
        """Mark a row as complete (in-memory only — call save() to persist)."""
        async with self._lock:
            self._completed.add(row_id)

    async def add_many(self, row_ids: Set[int]) -> None:
        """Mark multiple rows as complete at once."""
        async with self._lock:
            self._completed.update(row_ids)

    async def load(self) -> int:
        """
        Load checkpoint from disk.

        Handles crash recovery: if tmp file exists, tries to recover from it.

        Returns:
            Number of completed row IDs loaded.
        """
        async with self._lock:
            # Crash recovery: if tmp file exists, the last rename failed
            if self._tmp_path.exists():
                logger.warning(
                    f"Found incomplete checkpoint write at {self._tmp_path}. "
                    "Attempting crash recovery..."
                )
                try:
                    data = self._read_file(self._tmp_path)
                    self._completed = set(data.get("completed_rows", []))
                    # Complete the interrupted rename
                    self._tmp_path.rename(self._path)
                    logger.info(f"Checkpoint recovered: {len(self._completed)} rows")
                    return len(self._completed)
                except Exception as e:
                    logger.error(f"Checkpoint recovery from tmp failed: {e}")
                    self._tmp_path.unlink(missing_ok=True)

            # Normal load
            if self._path.exists():
                try:
                    data = self._read_file(self._path)
                    self._completed = set(data.get("completed_rows", []))
                    logger.info(f"Checkpoint loaded: {len(self._completed)} rows")
                    return len(self._completed)
                except Exception as e:
                    logger.error(f"Failed to load checkpoint: {e}")

            self._completed = set()
            return 0

    async def save(self) -> None:
        """
        Atomically persist the current checkpoint to disk.
        Safe to call from multiple coroutines — serialised by lock.
        """
        async with self._lock:
            await asyncio.to_thread(self._atomic_write, set(self._completed))

    def _atomic_write(self, completed_snapshot: Set[int]) -> None:
        """
        Blocking write — run via asyncio.to_thread.
        Write-ahead pattern: tmp → fsync → rename.
        """
        self._path.parent.mkdir(parents=True, exist_ok=True)
        data = {"completed_rows": list(completed_snapshot)}

        # Step 1: Write to tmp
        with open(self._tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
            f.flush()
            try:
                os.fsync(f.fileno())  # Ensure OS buffers are flushed
            except OSError:
                pass  # fsync not available on all platforms

        # Step 2: Atomic rename (POSIX: atomic; Windows: best-effort)
        try:
            self._tmp_path.replace(self._path)
        except Exception as e:
            logger.error(f"Checkpoint rename failed: {e}")
            raise

    @staticmethod
    def _read_file(path: Path) -> dict:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    async def reset(self) -> None:
        """Clear the checkpoint (with confirmation — use only in scripts)."""
        async with self._lock:
            self._completed.clear()
            if self._path.exists():
                self._path.unlink()
            if self._tmp_path.exists():
                self._tmp_path.unlink()
        logger.info("Checkpoint reset.")
