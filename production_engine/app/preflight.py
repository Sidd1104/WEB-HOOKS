import os
import shutil
import logging
from pathlib import Path
from typing import List, Tuple
from ..config.settings import settings

logger = logging.getLogger(__name__)

class PreflightCheckError(Exception):
    """Raised when one or more critical pre-flight checks fail."""
    pass

class PreflightChecklist:
    """
    Performs system and configuration checks before starting the engine.
    """

    def __init__(self) -> None:
        self.critical_errors: List[str] = []
        self.warnings: List[str] = []

    async def run_all(self, router=None) -> bool:
        """
        Runs all pre-flight checks.
        Returns:
            True if all checks pass, otherwise raises PreflightCheckError.
        """
        logger.info("Starting pre-flight checklist...")
        
        self.check_files_and_directories()
        self.check_disk_space()
        self.check_concurrency_limits()
        self.check_api_keys()
        
        if router:
            await self.check_provider_connectivity(router)

        if self.warnings:
            for warning in self.warnings:
                print(f"⚠️ PRE-FLIGHT WARNING: {warning}")
                logger.warning(warning)

        if self.critical_errors:
            for err in self.critical_errors:
                print(f"❌ PRE-FLIGHT CRITICAL: {err}")
                logger.critical(err)
            raise PreflightCheckError(
                f"Pre-flight checks failed with {len(self.critical_errors)} critical errors. "
                "Aborting execution."
            )

        logger.info("✓ Pre-flight checks passed successfully.")
        return True

    def check_files_and_directories(self) -> None:
        # 1. Input Excel accessibility
        input_path = settings.excel_input_path
        if not input_path.exists():
            self.critical_errors.append(f"Input Excel file not found: {input_path}")
        elif not os.access(input_path, os.R_OK):
            self.critical_errors.append(f"Input Excel file is not readable (permissions issue): {input_path}")

        # 2. Output Excel write lock check
        output_path = settings.excel_output_path
        if output_path.exists():
            if not os.access(output_path, os.W_OK):
                self.critical_errors.append(
                    f"Output Excel file is not writable: {output_path}. "
                    "Make sure it is not open in another program (e.g. Microsoft Excel)."
                )
            else:
                # Test opening the file in append mode to confirm no OS lock
                try:
                    with open(output_path, "a"):
                        pass
                except PermissionError:
                    self.warnings.append(
                        f"Output Excel file is write-locked by another process: {output_path}. "
                        "The engine will run and save results to an autosave file instead."
                    )
                except Exception as e:
                    self.warnings.append(f"Could not verify write lock on output Excel: {e}")

        # 3. Log and Queue dirs writable
        log_dir = settings.log_abs_dir
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            test_file = log_dir / ".preflight_write_test"
            test_file.write_text("ok")
            test_file.unlink()
        except Exception as e:
            self.critical_errors.append(f"Logs directory is not writable: {log_dir}. Error: {e}")

    def check_disk_space(self, min_mb: int = 100) -> None:
        """Verify there is enough free disk space for logs and caches."""
        log_dir = settings.log_abs_dir
        try:
            total, used, free = shutil.disk_usage(log_dir)
            free_mb = free / (1024 * 1024)
            if free_mb < min_mb:
                self.critical_errors.append(
                    f"Insufficient disk space in {log_dir.anchor}. "
                    f"Required: {min_mb}MB, Available: {free_mb:.1f}MB"
                )
        except Exception as e:
            self.warnings.append(f"Could not check disk space: {e}")

    def check_concurrency_limits(self) -> None:
        if settings.WORKER_COUNT < 1 or settings.WORKER_COUNT > 50:
            self.critical_errors.append(
                f"WORKER_COUNT configured outside limits: {settings.WORKER_COUNT}. "
                "Must be between 1 and 50."
            )

    def check_api_keys(self) -> None:
        active_providers = settings.ai_provider_list
        has_keys = False
        
        # Check keys for configured providers
        if "gemini_api" in active_providers and not settings.AI_GEMINI_API_KEY:
            self.warnings.append("AI_GEMINI_API_KEY is missing. 'gemini_api' provider will be skipped.")
        else:
            has_keys = True

        if "openai" in active_providers and not settings.AI_OPENAI_API_KEY:
            self.warnings.append("AI_OPENAI_API_KEY is missing. 'openai' provider will be skipped.")
        else:
            has_keys = True

        if "deepseek" in active_providers and not settings.AI_DEEPSEEK_API_KEY:
            self.warnings.append("AI_DEEPSEEK_API_KEY is missing. 'deepseek' provider will be skipped.")
        else:
            has_keys = True

        if "groq" in active_providers and not settings.AI_GROQ_API_KEY:
            self.warnings.append("AI_GROQ_API_KEY is missing. 'groq' provider will be skipped.")
        else:
            has_keys = True

        # Warn if falling back to browser (unreliable/slow) or Mock
        if "gemini_browser" in active_providers:
            self.warnings.append(
                "Using 'gemini_browser' (Playwright automation) which is slow and UI-sensitive. "
                "API keys are recommended for high throughput."
            )
            has_keys = True

        if not has_keys:
            self.warnings.append("No active AI provider keys configured. Falling back to MockProvider.")

    async def check_provider_connectivity(self, router) -> None:
        """Run connectivity check against the router's active providers."""
        logger.info("Testing provider connectivity health checks...")
        for name, provider in router._providers.items():
            if name == "gemini_browser":
                continue  # skip browser startup during pre-flight to save time
            try:
                is_healthy = await provider.health_check()
                if not is_healthy:
                    self.warnings.append(f"Connectivity test failed for AI provider: {name}")
            except Exception as e:
                self.warnings.append(f"Error checking health for AI provider '{name}': {e}")
