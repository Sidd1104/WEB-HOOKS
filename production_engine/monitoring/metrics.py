"""
production_engine/monitoring/metrics.py
=========================================
Thread-safe metrics collector for the Contact Enrichment Engine.
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Dict, Deque, Optional, Tuple, List


@dataclass
class WorkerState:
    status: str
    row_id: Optional[int] = None
    entity: str = ""

    def __str__(self) -> str:
        if self.row_id is not None:
            return f"Processing row {self.row_id}"
        return self.status


@dataclass
class MetricsSnapshot:
    """Immutable snapshot of all metrics at a point in time."""
    rows_total: int = 0
    rows_processed: int = 0
    rows_remaining: int = 0
    rows_success: int = 0
    rows_failed: int = 0
    rows_skipped: int = 0
    rows_dead_letter: int = 0
    emails_found: int = 0
    phones_found: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    total_retries: int = 0

    # Custom stats for 2.5
    duplicates_removed: int = 0
    search_calls: int = 0
    api_calls: int = 0
    api_cost_micro_usd: int = 0
    domain_cache_hits: int = 0
    company_cache_hits: int = 0

    # Pipeline Profiler timings (total seconds spent in each stage)
    time_spent_search: float = 0.0
    time_spent_scrape: float = 0.0
    time_spent_ai: float = 0.0
    time_spent_validate: float = 0.0

    # Per-provider stats
    ai_calls: Dict[str, int] = field(default_factory=dict)
    ai_failures: Dict[str, int] = field(default_factory=dict)
    ai_avg_latency: Dict[str, float] = field(default_factory=dict)

    # Per-worker state
    worker_states: Dict[int, any] = field(default_factory=dict)

    # Timing
    start_time: float = 0.0
    elapsed_seconds: float = 0.0
    rows_per_minute: float = 0.0
    avg_row_time: float = 0.0
    eta_seconds: Optional[float] = None
    recent_saved_rows: List[int] = field(default_factory=list)

    @property
    def completion_pct(self) -> float:
        return (self.rows_processed / self.rows_total * 100) if self.rows_total > 0 else 0.0

    @property
    def cache_hit_rate(self) -> float:
        total = self.cache_hits + self.cache_misses
        return (self.cache_hits / total) if total > 0 else 0.0

    @property
    def total_cost_usd(self) -> float:
        return self.api_cost_micro_usd / 1_000_000.0


class MetricsCollector:
    """
    Centralised, asyncio-safe metrics store.
    """

    def __init__(self) -> None:
        self._lock = asyncio.Lock()

        # Basic counters
        self._rows_total: int = 0
        self._rows_processed: int = 0
        self._rows_success: int = 0
        self._rows_failed: int = 0
        self._rows_skipped: int = 0
        self._rows_dead_letter: int = 0
        self._emails_found: int = 0
        self._phones_found: int = 0
        self._cache_hits: int = 0
        self._cache_misses: int = 0
        self._total_retries: int = 0

        # Custom stats for 2.5
        self._duplicates_removed: int = 0
        self._search_calls: int = 0
        self._api_calls: int = 0
        self._api_cost_micro_usd: int = 0
        self._domain_cache_hits: int = 0
        self._company_cache_hits: int = 0

        # Profiler timings
        self._time_spent_search: float = 0.0
        self._time_spent_scrape: float = 0.0
        self._time_spent_ai: float = 0.0
        self._time_spent_validate: float = 0.0

        # Per-provider
        self._ai_calls: Dict[str, int] = defaultdict(int)
        self._ai_failures: Dict[str, int] = defaultdict(int)
        self._ai_latency_window: Dict[str, Deque[float]] = defaultdict(lambda: deque(maxlen=100))

        # Per-worker state
        self._worker_states: Dict[int, any] = {}

        # Timing
        self._start_time: float = 0.0
        self._row_times: Deque[float] = deque(maxlen=200)
        self._recent_saved_rows: Deque[int] = deque(maxlen=15)

    # -------------------------------------------------------------------------
    # Setters / Incrementers
    # -------------------------------------------------------------------------

    async def set_start(self, total_rows: int) -> None:
        async with self._lock:
            self._start_time = time.time()
            self._rows_total = total_rows

    async def increment(self, counter: str, by: int = 1) -> None:
        async with self._lock:
            attr = f"_{counter}"
            current = getattr(self, attr, 0)
            setattr(self, attr, current + by)

    async def add_time(self, stage: str, elapsed: float) -> None:
        async with self._lock:
            attr = f"_time_spent_{stage}"
            if hasattr(self, attr):
                current = getattr(self, attr)
                setattr(self, attr, current + elapsed)

    async def record_row_complete(
        self,
        outcome: str,
        row_time: float,
        email_found: bool = False,
        phone_found: bool = False,
        row_id: Optional[int] = None,
    ) -> None:
        async with self._lock:
            self._rows_processed += 1
            self._row_times.append(row_time)
            if outcome in ("success", "cached"):
                self._rows_success += 1
                if row_id is not None:
                    self._recent_saved_rows.append(row_id)
            elif outcome == "skipped":
                self._rows_skipped += 1
            elif outcome == "failed":
                self._rows_failed += 1
            elif outcome == "dead_letter":
                self._rows_dead_letter += 1
            if email_found:
                self._emails_found += 1
            if phone_found:
                self._phones_found += 1

    async def record_cache_hit(self) -> None:
        async with self._lock:
            self._cache_hits += 1

    async def record_cache_miss(self) -> None:
        async with self._lock:
            self._cache_misses += 1

    async def record_retry(self) -> None:
        async with self._lock:
            self._total_retries += 1

    async def record_ai_call(
        self, provider: str, success: bool, latency: float
    ) -> None:
        async with self._lock:
            self._ai_calls[provider] += 1
            if not success:
                self._ai_failures[provider] += 1
            self._ai_latency_window[provider].append(latency)

    async def set_worker_state(self, worker_id: int, state: any) -> None:
        async with self._lock:
            self._worker_states[worker_id] = state

    async def set_total_rows(self, total: int) -> None:
        async with self._lock:
            self._rows_total = total

    # -------------------------------------------------------------------------
    # Snapshot
    # -------------------------------------------------------------------------

    async def snapshot(self) -> MetricsSnapshot:
        async with self._lock:
            now = time.time()
            elapsed = (now - self._start_time) if self._start_time else 0.0
            avg_row_time = (
                sum(self._row_times) / len(self._row_times)
                if self._row_times else 0.0
            )
            remaining = self._rows_total - self._rows_processed
            rpm = (self._rows_processed / (elapsed / 60)) if elapsed > 0 else 0.0

            eta: Optional[float] = None
            if self._rows_processed > 0 and remaining > 0 and elapsed > 0:
                eta = (elapsed / self._rows_processed) * remaining

            ai_avg: Dict[str, float] = {}
            for provider, window in self._ai_latency_window.items():
                ai_avg[provider] = sum(window) / len(window) if window else 0.0

            return MetricsSnapshot(
                rows_total=self._rows_total,
                rows_processed=self._rows_processed,
                rows_remaining=remaining,
                rows_success=self._rows_success,
                rows_failed=self._rows_failed,
                rows_skipped=self._rows_skipped,
                rows_dead_letter=self._rows_dead_letter,
                emails_found=self._emails_found,
                phones_found=self._phones_found,
                cache_hits=self._cache_hits,
                cache_misses=self._cache_misses,
                total_retries=self._total_retries,
                duplicates_removed=self._duplicates_removed,
                search_calls=self._search_calls,
                api_calls=self._api_calls,
                api_cost_micro_usd=self._api_cost_micro_usd,
                domain_cache_hits=self._domain_cache_hits,
                company_cache_hits=self._company_cache_hits,
                time_spent_search=self._time_spent_search,
                time_spent_scrape=self._time_spent_scrape,
                time_spent_ai=self._time_spent_ai,
                time_spent_validate=self._time_spent_validate,
                ai_calls=dict(self._ai_calls),
                ai_failures=dict(self._ai_failures),
                ai_avg_latency=ai_avg,
                worker_states=dict(self._worker_states),
                start_time=self._start_time,
                elapsed_seconds=elapsed,
                rows_per_minute=rpm,
                avg_row_time=avg_row_time,
                eta_seconds=eta,
                recent_saved_rows=list(self._recent_saved_rows),
            )


# Singleton Metrics
metrics = MetricsCollector()
