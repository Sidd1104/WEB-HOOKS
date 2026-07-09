"""
production_engine/app/lifecycle.py
===================================
Application Lifecycle and Signal Handler.

Ensures that SIGINT / SIGTERM signals are trapped and passed to the engine
to flush outstanding updates, close database connections, and save checkpoint
states safely.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import sys
from typing import Callable

logger = logging.getLogger(__name__)


class ApplicationLifecycle:
    """
    Manages process signals and triggers clean shutdowns.
    """

    def __init__(self, shutdown_callback: Callable[[], asyncio.Future | None]) -> None:
        self._shutdown_callback = shutdown_callback
        self._loop = asyncio.get_event_loop()
        self._setup_handlers()

    def _setup_handlers(self) -> None:
        if sys.platform != "win32":
            # POSIX signal trapping
            for sig in (signal.SIGINT, signal.SIGTERM):
                self._loop.add_signal_handler(
                    sig, lambda: asyncio.create_task(self._trigger_shutdown(sig))
                )
        else:
            # Windows signal trapping fallback (uses signal module directly)
            # Since add_signal_handler is not fully supported on Windows loop,
            # we rely on standard try/except loops in entry points, but we can hook
            # standard handler calls where applicable.
            pass

    async def _trigger_shutdown(self, sig: int) -> None:
        logger.warning(f"Trapped signal {sig} - Initiating graceful shutdown...")
        try:
            res = self._shutdown_callback()
            if asyncio.iscoroutine(res) or isinstance(res, asyncio.Future):
                await res
        except Exception as e:
            logger.error(f"Error during trapped signal shutdown: {e}")
        finally:
            sys.exit(0)
