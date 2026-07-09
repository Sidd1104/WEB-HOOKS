"""
production_engine/storage/base.py
===================================
Abstract StorageAdapter interface.

All storage backends (Excel, PostgreSQL, SQLite) implement this interface.
The pipeline stages only know about this interface — never the concrete
implementation. This is what enables the v1 → v2 migration (Excel → Postgres)
without touching any pipeline code.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List

from ..extractors.schema import ContactRecord, RawRecord


class StorageAdapter(ABC):
    """
    Abstract interface for reading input records and writing enriched results.

    Responsibilities:
    - Read raw records from the source (what we're enriching)
    - Write ContactRecords back (the enriched output)
    - Mark records as processed
    - Flush the write buffer to persistent storage
    """

    @abstractmethod
    async def load(self) -> None:
        """
        Initialise the adapter and load source data into memory.
        Called once at startup.
        """
        ...

    @abstractmethod
    async def get_unprocessed_ids(self) -> List[int]:
        """
        Return a list of row IDs that need processing.

        Respects settings.START_RECORD, settings.MAX_RECORDS, and
        settings.IGNORE_STATUS. The checkpoint manager is responsible for
        filtering already-completed IDs — this method does not filter them.

        Returns:
            List of row IDs, ordered naturally (ascending).
        """
        ...

    @abstractmethod
    async def get_record(self, row_id: int) -> RawRecord:
        """
        Retrieve the raw input data for a specific row.

        Args:
            row_id: The row ID to fetch.

        Returns:
            A RawRecord with all available input fields.

        Raises:
            KeyError: If the row_id does not exist.
        """
        ...

    @abstractmethod
    async def write_contact(self, row_id: int, contact: ContactRecord) -> None:
        """
        Write enriched contact data for a row.

        This may be buffered in memory (not immediately written to disk).
        Call flush() to persist all buffered writes.

        Args:
            row_id:  The source row ID.
            contact: The enriched ContactRecord to write.
        """
        ...

    @abstractmethod
    async def mark_processed(self, row_id: int) -> None:
        """
        Mark a row as Processed in the source.

        For Excel: sets the 'Status' column to 'Processed'.
        For Postgres: sets a processed_at timestamp.
        """
        ...

    @abstractmethod
    async def flush(self) -> None:
        """
        Persist all buffered writes to disk/database.

        Called every BATCH_SIZE rows and on shutdown.
        Must be idempotent — safe to call multiple times.
        """
        ...

    @abstractmethod
    async def close(self) -> None:
        """
        Clean up resources (close file handles, DB connections, etc.).
        Called on shutdown.
        """
        ...
