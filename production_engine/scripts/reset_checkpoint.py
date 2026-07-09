"""
scripts/reset_checkpoint.py
=============================
Utility script to safely reset the checkpoint.

Asks for confirmation before clearing. Use before starting a fresh run.
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from production_engine.config.settings import settings
from production_engine.checkpoints.manager import AtomicCheckpointManager


async def main():
    checkpoint_path = settings.log_abs_dir / "checkpoint.json"
    mgr = AtomicCheckpointManager(checkpoint_path)
    await mgr.load()
    count = len(mgr.completed)
    print(f"Current checkpoint has {count:,} completed rows.")
    confirm = input("Type 'RESET' to clear the checkpoint: ")
    if confirm.strip() == "RESET":
        await mgr.reset()
        print("✓ Checkpoint cleared.")
    else:
        print("Cancelled.")


if __name__ == "__main__":
    asyncio.run(main())
