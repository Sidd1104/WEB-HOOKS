"""
production_engine/storage/excel_adapter.py
============================================
Excel storage adapter — migrated and upgraded from the prototype's excel.py.

Key improvements over the prototype:
  - Implements StorageAdapter interface (swappable)
  - Separate input/output files (source file never modified — safer)
  - All writes buffered in memory, flushed atomically on flush()
  - Autosave recovery on file lock (carried over from prototype)
  - Header mapping is case-insensitive and fuzzy (partial match)
  - Thread-safe async I/O via asyncio.to_thread
  - Writes to output file include all original columns + enriched columns
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import openpyxl
from openpyxl.styles import Font, PatternFill
from openpyxl.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from ..extractors.schema import ContactRecord, RawRecord
from ..storage.base import StorageAdapter
from ..config.settings import settings
from ..validators.phone_validator import format_phone_display

logger = logging.getLogger(__name__)


class ExcelAdapter(StorageAdapter):
    """
    Reads from EXCEL_INPUT_FILE, writes enriched results to EXCEL_OUTPUT_FILE.

    The input file is never modified. The output file is a copy of the input
    with enriched columns added/updated. This preserves the original data and
    allows safe re-runs.
    """

    # Columns that the adapter enriches
    ENRICHED_COLUMNS = ["Email", "Phone", "City", "State", "Source Website", "Status", "Confidence"]

    def __init__(self) -> None:
        self._input_path = settings.excel_input_path
        self._output_path = settings.excel_output_path
        self._autosave_path = self._output_path.with_name(
            self._output_path.stem + "_autosave" + self._output_path.suffix
        )
        self._active_save_path: Path = self._output_path

        self._wb: Optional[Workbook] = None
        self._ws: Optional[Worksheet] = None
        self._headers: Dict[str, int] = {}          # header_name_lower → col_idx
        self._pending_writes: List[Tuple[int, ContactRecord]] = []
        self._pending_statuses: List[Tuple[int, str]] = []
        self._lock = asyncio.Lock()

    # -------------------------------------------------------------------------
    # Startup
    # -------------------------------------------------------------------------

    async def load(self) -> None:
        """Load workbook, set up output file, map headers."""
        await asyncio.to_thread(self._sync_load)

    def _sync_load(self) -> None:
        # If output file doesn't exist yet, copy from input
        if not self._output_path.exists():
            if not self._input_path.exists():
                raise FileNotFoundError(f"Input file not found: {self._input_path}")
            shutil.copy(self._input_path, self._output_path)
            logger.info(f"Created output file: {self._output_path}")

        # Autosave recovery
        if self._autosave_path.exists():
            logger.warning(f"Autosave file found: {self._autosave_path} — attempting recovery")
            try:
                shutil.copy(self._autosave_path, self._output_path)
                self._autosave_path.unlink()
                logger.info("Autosave recovered successfully.")
            except PermissionError:
                logger.warning("Output file locked. Writing to autosave instead.")
                self._active_save_path = self._autosave_path
            except Exception as e:
                logger.error(f"Autosave recovery failed: {e}")
                self._active_save_path = self._autosave_path
        else:
            self._active_save_path = self._output_path

        # Load workbook
        self._wb = openpyxl.load_workbook(str(self._active_save_path))
        self._ws = self._select_sheet()
        self._map_headers()
        self._ensure_enriched_columns()
        logger.info(f"Excel loaded: {self._active_save_path} ({self._ws.max_row - 1} data rows)")

    def _select_sheet(self) -> Worksheet:
        """Select the correct data sheet."""
        sheet_name = settings.EXCEL_SHEET_NAME
        if sheet_name and sheet_name in self._wb.sheetnames:
            return self._wb[sheet_name]
        # Auto-detect: first non-Status sheet
        for name in self._wb.sheetnames:
            if name.lower() != "status":
                return self._wb[name]
        return self._wb.active

    def _map_headers(self) -> None:
        """Build case-insensitive header → column index mapping."""
        self._headers.clear()
        for col_idx, cell in enumerate(self._ws[1], start=1):
            if cell.value:
                self._headers[str(cell.value).strip().lower()] = col_idx
        logger.debug(f"Headers mapped: {list(self._headers.keys())}")

    def _ensure_enriched_columns(self) -> None:
        """Add any missing enriched columns to the header row."""
        for col_name in self.ENRICHED_COLUMNS:
            if col_name.lower() not in self._headers:
                new_col = self._ws.max_column + 1
                cell = self._ws.cell(row=1, column=new_col, value=col_name)
                cell.font = Font(bold=True)
                cell.fill = PatternFill("solid", fgColor="D9EAD3")
                self._headers[col_name.lower()] = new_col
                logger.debug(f"Added column '{col_name}' at index {new_col}")

    # -------------------------------------------------------------------------
    # Reading
    # -------------------------------------------------------------------------

    async def get_unprocessed_ids(self) -> List[int]:
        return await asyncio.to_thread(self._sync_get_unprocessed_ids)

    def _sync_get_unprocessed_ids(self) -> List[int]:
        rows: List[int] = []
        start_row = settings.START_RECORD + 1  # +1 for header row
        max_records = settings.MAX_RECORDS
        ignore_status = settings.IGNORE_STATUS

        status_col = self._get_col("status")
        email_col = self._get_col("email")
        phone_col = self._get_col("phone")
        city_col = self._get_col("city")
        state_col = self._get_col("state")
        website_col = self._get_col("source website") or self._get_col("website")

        for row_idx in range(start_row, self._ws.max_row + 1):
            if max_records and len(rows) >= max_records:
                break

            def v(col):
                return self._ws.cell(row=row_idx, column=col).value if col else None

            # Skip if already processed (unless ignore_status)
            if not ignore_status and status_col and v(status_col) == "Processed":
                continue

            # Include if any key field is missing
            missing = not all([v(email_col), v(phone_col), v(city_col),
                               v(state_col), v(website_col)])
            if missing:
                rows.append(row_idx)

        return rows

    async def get_record(self, row_id: int) -> RawRecord:
        return await asyncio.to_thread(self._sync_get_record, row_id)

    def _sync_get_record(self, row_id: int) -> RawRecord:
        def v(col_name: str) -> str:
            col = self._get_col(col_name)
            if not col:
                return ""
            val = self._ws.cell(row=row_id, column=col).value
            return str(val).strip() if val else ""

        first = v("first name") or v("firstname")
        last = v("last name") or v("lastname")
        entity_name = f"{first} {last}".strip() or v("name") or v("company")

        return RawRecord(
            row_id=row_id,
            entity_name=entity_name,
            first_name=first,
            last_name=last,
            npi=v("npi"),
            specialty=v("specialty name") or v("specialty"),
            existing_city=v("city"),
            existing_state=v("state"),
            existing_email=v("email"),
            existing_phone=v("phone"),
            existing_website=v("source website") or v("website"),
        )

    # -------------------------------------------------------------------------
    # Writing (buffered)
    # -------------------------------------------------------------------------

    async def write_contact(self, row_id: int, contact: ContactRecord) -> None:
        """Buffer a write. Call flush() to persist."""
        async with self._lock:
            self._pending_writes.append((row_id, contact))

    async def mark_processed(self, row_id: int, status: str = "Processed") -> None:
        """Mark a row with a specific status in memory (buffered)."""
        async with self._lock:
            self._pending_statuses.append((row_id, status))

    async def flush(self) -> None:
        """Apply all buffered writes and save to disk."""
        async with self._lock:
            if not self._pending_writes and not self._pending_statuses and not self._wb:
                return

            # Apply pending writes to workbook in memory
            for row_id, contact in self._pending_writes:
                self._apply_contact(row_id, contact)
            self._pending_writes.clear()

            # Apply pending status updates
            status_col = self._get_col("status")
            if status_col:
                for row_id, status in self._pending_statuses:
                    self._ws.cell(row=row_id, column=status_col).value = status
            self._pending_statuses.clear()

            # Update status sheet
            self._update_status_sheet()

            # Save asynchronously
            await asyncio.to_thread(self._sync_save)

    def _apply_contact(self, row_id: int, contact: ContactRecord) -> None:
        """Write a ContactRecord into the workbook in memory."""
        def set_cell(col_name: str, value) -> None:
            col = self._get_col(col_name)
            if col and value:
                self._ws.cell(row=row_id, column=col).value = value

        set_cell("email", contact.email)
        set_cell("phone", format_phone_display(contact.phone) if contact.phone else "")
        set_cell("city", contact.city)
        set_cell("state", contact.state)
        set_cell("source website", contact.website)
        set_cell("status", "Processed")
        set_cell("confidence", f"{contact.confidence_score:.0%}")

    def _update_status_sheet(self) -> None:
        """Update/create a Status sheet with run statistics."""
        sheet_name = "Status"
        if sheet_name in self._wb.sheetnames:
            status_ws = self._wb[sheet_name]
            status_ws.delete_rows(1, status_ws.max_row + 1)
        else:
            status_ws = self._wb.create_sheet(sheet_name, 0)

        status_ws.cell(row=1, column=1, value="Metric").font = Font(bold=True)
        status_ws.cell(row=1, column=2, value="Value").font = Font(bold=True)
        status_ws.cell(row=2, column=1, value="Last Saved")
        status_ws.cell(row=2, column=2, value=time.strftime("%Y-%m-%d %H:%M:%S"))

    def _sync_save(self) -> None:
        """Blocking save with autosave fallback."""
        retries = 3
        while retries > 0:
            try:
                self._wb.save(str(self._active_save_path))
                # Clean up autosave if we saved to main
                if self._active_save_path == self._output_path \
                        and self._autosave_path.exists():
                    try:
                        self._autosave_path.unlink()
                    except Exception:
                        pass
                logger.debug(f"Saved to {self._active_save_path}")
                return
            except PermissionError:
                logger.warning(
                    f"Permission denied on {self._active_save_path}. "
                    f"Switching to autosave: {self._autosave_path}"
                )
                self._active_save_path = self._autosave_path
                retries -= 1
            except Exception as e:
                logger.error(f"Save failed: {e}")
                return

    async def close(self) -> None:
        await self.flush()

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

    def _get_col(self, name: str) -> Optional[int]:
        """Get column index by name (exact or partial match)."""
        name_lower = name.lower()
        if name_lower in self._headers:
            return self._headers[name_lower]
        # Partial match
        for header, idx in self._headers.items():
            if name_lower in header:
                return idx
        return None
