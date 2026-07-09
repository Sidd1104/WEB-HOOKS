"""
production_engine/pipeline/stage_01_import.py — Load raw record from storage
production_engine/pipeline/stage_02_cache_check.py — Short-circuit on cache hit
production_engine/pipeline/stage_05_ai_research.py — AI provider query
production_engine/pipeline/stage_06_validate.py — Data validation & scoring
production_engine/pipeline/stage_07_export.py — Write to storage
production_engine/pipeline/stage_08_checkpoint.py — Persist checkpoint

All stages in one file for initial scaffold — split into separate files in Phase 3.
"""
