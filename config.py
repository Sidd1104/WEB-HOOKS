import os

# File paths
EXCEL_FILENAME = "us_investors_export.xlsx"
EXCEL_FILEPATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), EXCEL_FILENAME)

# Browser Configuration
BROWSER_USER_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "playwright_profile")
HEADLESS = False  # Keep false to allow user to solve CAPTCHAs or login initially
DEBUG_MODE = True  # Highlights Playwright actions in the terminal and takes screenshots on error

# Target URL (Google Gemini)
AI_URL = "https://gemini.google.com/app"

# Concurrency & Performance
WORKER_COUNT = 3         # Number of concurrent browser worker pages
BATCH_SIZE = 20          # Save and write in batches of 20 rows
REQUEST_TIMEOUT = 90     # Max time in seconds to wait for a response

# Retry Logic
MAX_RETRIES = 3
RETRY_DELAY_SECONDS = 5

# Processing Logic
START_RECORD = 1201  # Skips the first 1200 records and starts at the 1201st record
MAX_RECORDS = 200    # Only process this many records (for testing purposes)
IGNORE_STATUS = False # If True, will process rows even if they are marked as 'Processed' in the Excel sheet

# Logging & Monitoring
LOGS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
CHECKPOINT_FILE = os.path.join(LOGS_DIR, "checkpoint.json")
LOGGING_ENABLED = True
PROGRESS_REFRESH_RATE = 1.0  # Refresh rate of terminal dashboard in seconds
