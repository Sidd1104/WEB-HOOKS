"""
scripts/requeue_failed.py
==========================
Move dead letter jobs back into the main queue for retry.
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from production_engine.config.settings import settings
from production_engine.queue.sqlite_queue import SqliteQueue


async def main():
    if settings.QUEUE_BACKEND != "sqlite":
        print("This script only works with the sqlite queue backend.")
        return

    queue = SqliteQueue(settings.queue_db_abs_path)
    count = await queue.dead_letter_count()
    print(f"Dead letter queue has {count:,} items.")
    if count == 0:
        print("Nothing to re-queue.")
        return
    confirm = input(f"Re-queue all {count} items? (yes/no): ")
    if confirm.strip().lower() == "yes":
        requeued = await queue.requeue_dead_letters()
        print(f"✓ Re-queued {requeued:,} items.")
    else:
        print("Cancelled.")


if __name__ == "__main__":
    asyncio.run(main())
