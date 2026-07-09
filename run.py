"""
run.py — Production entry point for the Contact Enrichment Engine v2.

The original main.py (prototype) is preserved untouched.
This file launches the new production engine.

Usage:
    python run.py
    python run.py --dry-run
    python run.py --workers 5
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

# Ensure the project root is on sys.path
sys.path.insert(0, str(Path(__file__).parent))

# Ensure stdout and stderr support UTF-8 on Windows
if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass


def setup_logging(console: bool = False) -> None:
    """Configure structured logging before the engine starts."""
    from production_engine.config.settings import settings

    log_dir = settings.log_abs_dir
    log_dir.mkdir(parents=True, exist_ok=True)

    log_level = getattr(logging, settings.LOG_LEVEL, logging.INFO)

    # Root logger handlers
    handlers = []

    if settings.LOGGING_ENABLED:
        file_handler = logging.FileHandler(
            log_dir / "app.log", encoding="utf-8"
        )
        file_handler.setLevel(log_level)
        file_handler.setFormatter(
            logging.Formatter(
                "%(asctime)s [%(levelname)s] %(name)s — %(message)s"
            )
        )
        handlers.append(file_handler)

    # Console stream logging (for --no-dashboard mode)
    if console:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(log_level)
        console_handler.setFormatter(
            logging.Formatter(
                "%(asctime)s [%(levelname)s] %(message)s"
            )
        )
        handlers.append(console_handler)

    # Error log — errors only, for quick diagnosis
    error_handler = logging.FileHandler(
        log_dir / "errors.log", encoding="utf-8"
    )
    error_handler.setLevel(logging.ERROR)
    error_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s — %(message)s")
    )
    handlers.append(error_handler)

    logging.basicConfig(
        level=log_level,
        handlers=handlers,
        force=True,
    )

    # Suppress noisy third-party loggers
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("playwright").setLevel(logging.WARNING)
    logging.getLogger("asyncio").setLevel(logging.WARNING)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Contact Enrichment Engine v2 — Production Runner"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run the pipeline but do not write results to storage.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="Override WORKER_COUNT from .env",
    )
    parser.add_argument(
        "--max-records",
        type=int,
        default=None,
        help="Override MAX_RECORDS from .env (0 = all)",
    )
    parser.add_argument(
        "--start-record",
        type=int,
        default=None,
        help="Override START_RECORD from .env",
    )
    parser.add_argument(
        "--no-dashboard",
        action="store_true",
        help="Disable rich screen layout and stream details directly to the terminal.",
    )
    return parser.parse_args()


async def main() -> None:
    args = parse_args()

    # Apply CLI overrides to settings BEFORE importing the engine
    # (settings is a singleton — override env vars before it reads them)
    if args.dry_run:
        os.environ["DRY_RUN"] = "true"
    if args.workers is not None:
        os.environ["WORKER_COUNT"] = str(args.workers)
    if args.max_records is not None:
        os.environ["MAX_RECORDS"] = str(args.max_records)
    if args.start_record is not None:
        os.environ["START_RECORD"] = str(args.start_record)
    if args.no_dashboard:
        os.environ["NO_DASHBOARD"] = "true"

    setup_logging(console=args.no_dashboard)
    logger = logging.getLogger(__name__)

    print()
    print("=" * 62)
    print("  Contact Enrichment Engine v2.0  |  Production Mode")
    print("=" * 62)

    if args.dry_run:
        print("  ⚠️  DRY RUN: No data will be written to storage.")

    print()

    try:
        # Import here (after env var overrides are applied)
        from production_engine.app.engine import ContactEnrichmentEngine
        engine = ContactEnrichmentEngine()
        await engine.run()
    except KeyboardInterrupt:
        print("\n\n✓ Interrupted by user. Progress has been saved.")
    except Exception as e:
        logger.exception(f"Fatal engine error: {e}")
        print(f"\n[FATAL] {e}")
        sys.exit(1)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nSafe shutdown complete.")
