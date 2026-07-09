"""
production_engine/app/engine.py
=================================
The top-level orchestrator for the Contact Enrichment Engine.

Wires all subsystems and runs the pipeline.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import List, Optional

from ..config.settings import settings
from ..storage.excel_adapter import ExcelAdapter
from ..queue.sqlite_queue import SqliteQueue
from ..queue.memory_queue import MemoryQueue
from ..cache.disk_cache import DiskCache
from ..cache.memory_cache import MemoryCache
from ..checkpoints.manager import AtomicCheckpointManager
from ..monitoring.metrics import metrics as global_metrics
from ..monitoring.dashboard import run_dashboard
from ..extractors.dedup import DuplicateDetector
from ..search.tavily import TavilySearchService
from ..scrapers.http_scraper import HTTPScraper
from ..ai.providers.gemini_browser import GeminiBrowserProvider
from ..ai.providers.gemini_api import GeminiAPIProvider
from ..ai.providers.openai_provider import OpenAIProvider
from ..ai.providers.deepseek_provider import DeepSeekProvider
from ..ai.providers.groq_provider import GroqProvider
from ..ai.router import ProviderRouter
from ..pipeline.stage_01_import import ImportStage
from ..pipeline.stage_01b_dedup import DedupStage
from ..pipeline.stage_02_cache_check import CacheCheckStage
from ..pipeline.stage_03_search import SearchStage
from ..pipeline.stage_04_scrape import ScrapeStage
from ..pipeline.stage_05_ai_research import AIResearchStage
from ..pipeline.stage_06_validate import ValidateStage
from ..pipeline.stage_07_export import ExportStage
from ..pipeline.stage_08_checkpoint import CheckpointStage
from ..workers.pool import WorkerPool
from ..workers.supervisor import WorkerSupervisor

logger = logging.getLogger(__name__)


class ContactEnrichmentEngine:
    """
    Wires the entire Contact Enrichment Engine together and runs it.
    """

    def __init__(self) -> None:
        self._storage: Optional[ExcelAdapter] = None
        self._queue = None
        self._cache = None
        self._checkpoint: Optional[AtomicCheckpointManager] = None
        self._router: Optional[ProviderRouter] = None
        self._worker_pool: Optional[WorkerPool] = None
        self._dashboard_task: Optional[asyncio.Task] = None
        self._browser_provider: Optional[GeminiBrowserProvider] = None
        
        # Phase 2.5 New Services
        self._dedup: Optional[DuplicateDetector] = None
        self._search_service: Optional[TavilySearchService] = None
        self._scraper: Optional[HTTPScraper] = None

    async def run(self) -> None:
        logger.info("=" * 60)
        logger.info("Contact Enrichment Engine v2.5 starting...")
        logger.info("=" * 60)

        try:
            await self._startup()
            await self._run_pipeline()
        except (KeyboardInterrupt, asyncio.CancelledError):
            logger.info("Graceful shutdown initiated by user...")
        except Exception as e:
            logger.exception(f"Engine fatal error: {e}")
        finally:
            await self._shutdown()

    async def _startup(self) -> None:
        # Run pre-flight checklist initial system checks
        from .preflight import PreflightChecklist, PreflightCheckError
        preflight = PreflightChecklist()
        preflight.check_files_and_directories()
        preflight.check_disk_space()
        preflight.check_concurrency_limits()
        preflight.check_api_keys()
        
        if preflight.critical_errors:
            for err in preflight.critical_errors:
                print(f"❌ PRE-FLIGHT CRITICAL: {err}")
            raise PreflightCheckError("Pre-flight checklist found critical errors. Aborting.")

        # 1. Storage
        print("Loading storage adapter...")
        self._storage = ExcelAdapter()
        await self._storage.load()

        # 2. Checkpoint
        checkpoint_path = settings.log_abs_dir / "checkpoint.json"
        self._checkpoint = AtomicCheckpointManager(checkpoint_path)
        completed_count = await self._checkpoint.load()

        # 3. Queue
        print("Initialising job queue...")
        unprocessed_ids = await self._storage.get_unprocessed_ids()
        pending_ids = [r for r in unprocessed_ids if not self._checkpoint.is_completed(r)]

        if not pending_ids:
            print("✓ No unprocessed records found. Nothing to do.")
            return

        print(f"✓ Found {len(pending_ids):,} records to process.")

        if settings.QUEUE_BACKEND == "sqlite":
            # Clear stale queue database and WAL files at startup to ensure a clean run
            try:
                db_path = settings.queue_db_abs_path
                for ext in ["", "-wal", "-shm"]:
                    target_path = db_path.with_name(db_path.name + ext)
                    if target_path.exists():
                        target_path.unlink()
                logger.info(f"Cleared stale queue database and logs: {db_path}")
            except Exception as e:
                logger.warning(f"Could not clear queue database: {e}")
            self._queue = SqliteQueue(settings.queue_db_abs_path, max_retries=settings.MAX_RETRIES)
        else:
            self._queue = MemoryQueue(max_retries=settings.MAX_RETRIES)

        await self._queue.enqueue_many(pending_ids)

        # 4. Cache & Duplicate Detector
        if settings.CACHE_BACKEND == "disk":
            self._cache = DiskCache(settings.cache_abs_dir / "cache.db")
        else:
            self._cache = MemoryCache()

        self._dedup = DuplicateDetector()

        # 5. Search & Scrapers
        self._search_service = TavilySearchService()
        self._scraper = HTTPScraper()

        # 6. AI Providers & Router
        print("Initialising AI providers & router...")
        providers = await self._build_providers()
        self._router = ProviderRouter(providers)
        
        # Test provider connectivity in background/pre-flight
        await preflight.check_provider_connectivity(self._router)
        if preflight.warnings:
            for warn in preflight.warnings:
                print(f"⚠️ PRE-FLIGHT WARNING: {warn}")

        # Reset provider health to clean state after preflight checks
        self._router.reset_health()
        self._router.start_health_checks()

        # 7. Metrics
        await global_metrics.set_start(total_rows=len(pending_ids))

        # 8. Pipeline stages
        stages = [
            ImportStage(self._storage),
            DedupStage(self._dedup),
            CacheCheckStage(self._cache),
            SearchStage(self._search_service, self._cache),
            ScrapeStage(self._scraper),
            AIResearchStage(self._router),
            ValidateStage(),
            ExportStage(self._storage, self._cache, self._dedup),
            CheckpointStage(self._checkpoint),
        ]

        # 9. Worker pool
        self._worker_pool = WorkerPool(
            queue=self._queue,
            stages=stages,
            metrics_collector=global_metrics,
            on_batch_complete=self._on_batch_complete,
        )

        # 10. Dashboard
        self._dashboard_task = asyncio.create_task(
            run_dashboard(global_metrics, plain_mode=settings.NO_DASHBOARD), name="dashboard"
        )

    async def _build_providers(self) -> list:
        providers = []
        for name in settings.ai_provider_list:
            if name == "gemini_api" and settings.AI_GEMINI_API_KEY:
                providers.append(GeminiAPIProvider())
            elif name == "openai" and settings.AI_OPENAI_API_KEY:
                providers.append(OpenAIProvider())
            elif name == "deepseek" and settings.AI_DEEPSEEK_API_KEY:
                providers.append(DeepSeekProvider())
            elif name == "groq" and settings.AI_GROQ_API_KEY:
                providers.append(GroqProvider())
            elif name == "gemini_browser":
                self._browser_provider = GeminiBrowserProvider()
                await self._browser_provider.start()
                providers.append(self._browser_provider)

        if not providers:
            # Fallback to mock for local testing if no keys are provided
            from ..ai.providers.mock_provider import MockProvider
            logger.warning("No API keys found. Falling back to MockProvider.")
            providers.append(MockProvider())

        return providers

    async def _run_pipeline(self) -> None:
        if not self._worker_pool:
            return
            
        # Start stuck worker supervisor in parallel
        supervisor = WorkerSupervisor(
            self._worker_pool._tasks,
            max_runtime=settings.WORKER_STUCK_TIMEOUT_SECONDS
        )
        await supervisor.start()
        
        try:
            await self._worker_pool.run()
        finally:
            await supervisor.stop()

    async def _on_batch_complete(self) -> None:
        try:
            if self._storage:
                await self._storage.flush()
            if self._checkpoint:
                await self._checkpoint.save()
        except Exception as e:
            logger.error(f"Batch flush failed: {e}")

    async def _shutdown(self) -> None:
        logger.info("Shutting down engine...")

        if self._worker_pool:
            await self._worker_pool.stop()

        if self._dashboard_task and not self._dashboard_task.done():
            self._dashboard_task.cancel()
            try:
                await self._dashboard_task
            except asyncio.CancelledError:
                pass

        print("\nSaving final batch...")
        await self._on_batch_complete()

        if self._search_service:
            try:
                await self._search_service.close()
            except Exception:
                pass

        if self._scraper:
            try:
                await self._scraper.close()
            except Exception:
                pass

        if self._router:
            await self._router.stop()

        if self._storage:
            await self._storage.close()

        logger.info("Engine shutdown complete.")
        print("✓ Done. All data saved.")
