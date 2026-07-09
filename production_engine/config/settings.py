"""
production_engine/config/settings.py
=====================================
Centralised, type-safe configuration via Pydantic Settings + python-dotenv.

All environment variables are validated on startup. Bad config fails fast.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Literal, Optional

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """
    All configurable parameters for the Contact Enrichment Engine.
    Values are loaded from the environment / .env file.
    """

    model_config = SettingsConfigDict(
        env_file=str(_PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # -------------------------------------------------------------------------
    # Storage
    # -------------------------------------------------------------------------
    EXCEL_INPUT_FILE: str = "us_investors_export.xlsx"
    EXCEL_OUTPUT_FILE: str = "us_investors_enriched.xlsx"
    EXCEL_SHEET_NAME: Optional[str] = None

    @property
    def excel_input_path(self) -> Path:
        p = Path(self.EXCEL_INPUT_FILE)
        return p if p.is_absolute() else _PROJECT_ROOT / p

    @property
    def excel_output_path(self) -> Path:
        p = Path(self.EXCEL_OUTPUT_FILE)
        return p if p.is_absolute() else _PROJECT_ROOT / p

    # -------------------------------------------------------------------------
    # Processing
    # -------------------------------------------------------------------------
    START_RECORD: int = Field(default=1, ge=1)
    MAX_RECORDS: int = Field(default=0, ge=0)
    WORKER_COUNT: int = Field(default=3, ge=1, le=50)
    BATCH_SIZE: int = Field(default=25, ge=1)
    IGNORE_STATUS: bool = False
    DRY_RUN: bool = False

    # -------------------------------------------------------------------------
    # Queue
    # -------------------------------------------------------------------------
    QUEUE_BACKEND: Literal["memory", "sqlite"] = "sqlite"
    QUEUE_DB_PATH: str = "logs/queue.db"

    @property
    def queue_db_abs_path(self) -> Path:
        p = Path(self.QUEUE_DB_PATH)
        return p if p.is_absolute() else _PROJECT_ROOT / p

    # -------------------------------------------------------------------------
    # Cache
    # -------------------------------------------------------------------------
    CACHE_BACKEND: Literal["memory", "disk"] = "disk"
    CACHE_DIR: str = ".cache"
    CACHE_DOMAIN_TTL_DAYS: int = 30
    CACHE_HTML_TTL_DAYS: int = 7
    CACHE_CONTACT_PAGE_TTL_DAYS: int = 14
    CACHE_AI_TTL_HOURS: int = 24
    CACHE_EMAIL_TTL_DAYS: int = 7
    CACHE_PHONE_TTL_DAYS: int = 7

    @property
    def cache_abs_dir(self) -> Path:
        p = Path(self.CACHE_DIR)
        return p if p.is_absolute() else _PROJECT_ROOT / p

    # -------------------------------------------------------------------------
    # AI Providers
    # -------------------------------------------------------------------------
    AI_PROVIDER_ORDER: str = "gemini_api,openai,deepseek,groq"
    AI_FALLBACK_ENABLED: bool = True

    # Gemini REST API
    AI_GEMINI_API_KEY: Optional[str] = None
    AI_GEMINI_MODEL: str = "gemini-2.5-flash"
    AI_GEMINI_API_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta"

    # OpenAI
    AI_OPENAI_API_KEY: Optional[str] = None
    AI_OPENAI_MODEL: str = "gpt-4o-mini"
    AI_OPENAI_BASE_URL: str = "https://api.openai.com/v1"

    # DeepSeek
    AI_DEEPSEEK_API_KEY: Optional[str] = None
    AI_DEEPSEEK_MODEL: str = "deepseek-chat"
    AI_DEEPSEEK_BASE_URL: str = "https://api.deepseek.com/v1"

    # Groq
    AI_GROQ_API_KEY: Optional[str] = None
    AI_GROQ_MODEL: str = "llama-3.1-8b-instant"
    AI_GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"

    # Gemini Browser (Playwright fallback)
    AI_GEMINI_URL: str = "https://gemini.google.com/app"

    # Router Scoring Weights
    WEIGHT_HEALTH: float = 100.0
    WEIGHT_LATENCY: float = 1.0
    WEIGHT_ERROR: float = 2.0
    WEIGHT_QUEUE: float = 5.0
    WEIGHT_COST: float = 10.0

    @property
    def ai_provider_list(self) -> List[str]:
        return [p.strip() for p in self.AI_PROVIDER_ORDER.split(",") if p.strip()]

    # -------------------------------------------------------------------------
    # Timeouts & Retries
    # -------------------------------------------------------------------------
    REQUEST_TIMEOUT_SECONDS: float = 90.0
    MAX_RETRIES: int = Field(default=3, ge=1)
    RETRY_DELAY_SECONDS: float = 5.0
    WORKER_STUCK_TIMEOUT_SECONDS: float = 300.0

    # -------------------------------------------------------------------------
    # Browser
    # -------------------------------------------------------------------------
    HEADLESS: bool = False
    BROWSER_PROFILE_DIR: str = "playwright_profile"

    @property
    def browser_profile_abs_dir(self) -> Path:
        p = Path(self.BROWSER_PROFILE_DIR)
        return p if p.is_absolute() else _PROJECT_ROOT / p

    # -------------------------------------------------------------------------
    # Search Backend
    # -------------------------------------------------------------------------
    SEARCH_PROVIDER: Literal["none", "duckduckgo", "tavily"] = "none"
    TAVILY_API_KEY: Optional[str] = None

    # -------------------------------------------------------------------------
    # Logging
    # -------------------------------------------------------------------------
    LOG_DIR: str = "logs"
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    LOGGING_ENABLED: bool = True
    LOG_PII: bool = False

    @property
    def log_abs_dir(self) -> Path:
        p = Path(self.LOG_DIR)
        return p if p.is_absolute() else _PROJECT_ROOT / p

    # -------------------------------------------------------------------------
    # Monitoring
    # -------------------------------------------------------------------------
    DASHBOARD_REFRESH_RATE: float = 1.0
    PROMETHEUS_ENABLED: bool = False
    PROMETHEUS_PORT: int = 9090
    NO_DASHBOARD: bool = False


# Module-level singleton
settings = Settings()
