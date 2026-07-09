import asyncio
import os
import sys
import time
import csv
import logging
from datetime import datetime
from typing import List, Dict, Any

import config
from excel import ExcelManager
from browser import BrowserManager
from prompt import generate_prompt, clean_investor_name
from parser import parse_ai_response

# Global statistics dictionary
stats = {
    'total': 0,
    'processed': 0,
    'remaining': 0,
    'success': 0,
    'failed': 0,
    'skipped': 0,
    'emails_found': 0,
    'phones_found': 0,
    'retries': 0,
    'api_failures': 0,
    'start_time': 0.0,
    'total_time': 0.0,
    'avg_time': 0.0,
    'worker_statuses': []
}

# Track checkpoint set
checkpoint_set = set()

def setup_logging():
    """Sets up the logs directory and log files if they do not exist."""
    if not config.LOGGING_ENABLED:
        return
        
    os.makedirs(config.LOGS_DIR, exist_ok=True)
    
    # Error logger
    log_format = "%(asctime)s [%(levelname)s] %(message)s"
    logging.basicConfig(
        filename=os.path.join(config.LOGS_DIR, "errors.log"),
        level=logging.ERROR,
        format=log_format
    )
    
    # Success log
    success_file = os.path.join(config.LOGS_DIR, "success.csv")
    if not os.path.exists(success_file):
        with open(success_file, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["Timestamp", "Row ID", "NPI", "Name", "City", "State", "Email", "Phone", "Website"])
            
    # Failed log
    failed_file = os.path.join(config.LOGS_DIR, "failed.csv")
    if not os.path.exists(failed_file):
        with open(failed_file, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["Timestamp", "Row ID", "NPI", "Name", "Reason"])
            
    # Retries log
    retries_file = os.path.join(config.LOGS_DIR, "retries.csv")
    if not os.path.exists(retries_file):
        with open(retries_file, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["Timestamp", "Row ID", "NPI", "Name", "Attempt", "Reason"])

async def log_csv(filename: str, row: List[Any]):
    """Appends a row to a CSV log file asynchronously."""
    if not config.LOGGING_ENABLED:
        return
    filepath = os.path.join(config.LOGS_DIR, filename)
    try:
        def _write():
            with open(filepath, "a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow([str(x) for x in row])
        await asyncio.to_thread(_write)
    except Exception as e:
        logging.error(f"Failed to write to log file {filename}: {e}")

def load_checkpoint() -> set:
    """Loads processed row indices from checkpoint file to support resuming."""
    import json
    if os.path.exists(config.CHECKPOINT_FILE):
        try:
            with open(config.CHECKPOINT_FILE, "r") as f:
                data = json.load(f)
                return set(data.get("processed_rows", []))
        except Exception as e:
            print(f"[WARNING] Failed to load checkpoint file: {e}")
            return set()
    return set()

def save_checkpoint(processed_rows: set):
    """Saves processed row indices to checkpoint file."""
    import json
    os.makedirs(config.LOGS_DIR, exist_ok=True)
    try:
        with open(config.CHECKPOINT_FILE, "w") as f:
            json.dump({"processed_rows": list(processed_rows)}, f)
    except Exception as e:
        logging.error(f"Failed to save checkpoint: {e}")

async def render_dashboard():
    """Periodically prints a live status dashboard of workers and statistics."""
    while True:
        try:
            elapsed = time.time() - stats['start_time']
            rpm = (stats['processed'] / (elapsed / 60)) if elapsed > 0 else 0.0
            
            eta_str = "N/A"
            if stats['processed'] > 0 and stats['remaining'] > 0:
                eta_seconds = (elapsed / stats['processed']) * stats['remaining']
                eta_str = time.strftime("%H:%M:%S", time.gmtime(eta_seconds))
                
            completion_pct = (stats['processed'] / stats['total'] * 100) if stats['total'] > 0 else 0.0
            
            # Draw beautiful terminal display
            os.system('cls' if os.name == 'nt' else 'clear')
            print("=" * 70)
            print("         GEMINI VC CONTACT HARVESTER - HIGH-PERFORMANCE DASHBOARD")
            print("=" * 70)
            print(f" Start Time: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(stats['start_time'])):<25} Elapsed: {time.strftime('%H:%M:%S', time.gmtime(elapsed))}")
            print(f" Progress:   {stats['processed']}/{stats['total']} ({completion_pct:.1f}%)               ETA:     {eta_str}")
            print(f" Rows/Min:   {rpm:.2f}                         Avg Time: {stats['avg_time']:.2f}s")
            print("-" * 70)
            print(f" SUCCESSFUL (Saved):   {stats['success']:<10} SKIPPED (No Contact): {stats['skipped']}")
            print(f" FAILED (Errors):      {stats['failed']:<10} RETRIES:             {stats['retries']}")
            print(f" API FAILURES:         {stats['api_failures']}")
            print(f" Emails Found:         {stats['emails_found']:<10} Phones Found:        {stats['phones_found']}")
            print("-" * 70)
            print(" Worker Statuses:")
            for idx, status in enumerate(stats['worker_statuses'], start=1):
                print(f"   Worker {idx}: {status}")
            print("=" * 70)
            print(" Press Ctrl+C to Stop processing safely and save progress.")
            print("=" * 70)
            
            await asyncio.sleep(config.PROGRESS_REFRESH_RATE)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logging.error(f"Error rendering dashboard: {e}")
            await asyncio.sleep(2)

async def worker(worker_id: int, queue: asyncio.Queue, browser_manager: BrowserManager, excel_manager: ExcelManager):
    """Worker loop that fetches targets from queue and queries Gemini concurrently."""
    # Stagger worker startup to avoid concurrent session conflicts
    stats['worker_statuses'][worker_id] = f"Staggering startup (waiting {worker_id * 8}s)..."
    await asyncio.sleep(worker_id * 8)
    
    try:
        page = await browser_manager.create_worker_page()
        await browser_manager.navigate_and_check_login(page)
    except Exception as e:
        stats['worker_statuses'][worker_id] = f"Initialization failed: {e}"
        logging.error(f"Worker {worker_id} failed to initialize: {e}")
        return
        
    stats['worker_statuses'][worker_id] = "Idle"
    
    while not queue.empty():
        row_idx = await queue.get()
        
        # Resumability check
        if row_idx in checkpoint_set:
            queue.task_done()
            continue
            
        row_data = excel_manager.get_row_data(row_idx)
        investor_name = f"{row_data['first_name']} {row_data['last_name']}".strip()
        cleaned_name = clean_investor_name(investor_name)
        
        stats['worker_statuses'][worker_id] = f"Scraping Row {row_idx} ({cleaned_name})"
        
        prompt = generate_prompt(
            npi=row_data['npi'],
            first_name=row_data['first_name'],
            last_name=row_data['last_name'],
            specialty=row_data['specialty']
        )
        
        start_row_time = time.time()
        response_text = ""
        success = False
        
        # Execute query with retry logic & exponential backoff
        for attempt in range(1, config.MAX_RETRIES + 1):
            try:
                response_text = await browser_manager.get_ai_response(page, prompt)
                if response_text:
                    success = True
                    break
                else:
                    stats['retries'] += 1
                    await log_csv("retries.csv", [datetime.now(), row_idx, row_data['npi'], investor_name, attempt, "Empty response"])
                    await asyncio.sleep(config.RETRY_DELAY_SECONDS * attempt)
            except Exception as e:
                stats['retries'] += 1
                stats['api_failures'] += 1
                logging.error(f"Error on row {row_idx}, worker {worker_id}, attempt {attempt}: {e}")
                await log_csv("retries.csv", [datetime.now(), row_idx, row_data['npi'], investor_name, attempt, str(e)])
                await asyncio.sleep(config.RETRY_DELAY_SECONDS * attempt)
                
        row_time = time.time() - start_row_time
        
        if success and response_text:
            parsed_data = parse_ai_response(response_text)
            
            # Check if any contact details were found
            has_details = any([parsed_data['city'], parsed_data['state'], parsed_data['email'], parsed_data['phone'], parsed_data['source_website']])
            
            if has_details:
                # Update main sheet in memory
                excel_manager.update_row_in_memory(
                    row_idx=row_idx,
                    city=parsed_data['city'],
                    state=parsed_data['state'],
                    email=parsed_data['email'],
                    phone=parsed_data['phone'],
                    source_website=parsed_data['source_website']
                )
                stats['success'] += 1
                if parsed_data['email']:
                    stats['emails_found'] += 1
                if parsed_data['phone']:
                    stats['phones_found'] += 1
                    
                await log_csv("success.csv", [
                    datetime.now(), row_idx, row_data['npi'], investor_name,
                    parsed_data['city'], parsed_data['state'], parsed_data['email'],
                    parsed_data['phone'], parsed_data['source_website']
                ])
            else:
                stats['skipped'] += 1
                await log_csv("failed.csv", [datetime.now(), row_idx, row_data['npi'], investor_name, "No verified details found by Gemini"])
        else:
            stats['failed'] += 1
            await log_csv("failed.csv", [datetime.now(), row_idx, row_data['npi'], investor_name, "API error / timed out"])
            
        # Update row Status to Processed in memory
        excel_manager.mark_as_processed_in_memory(row_idx)
        checkpoint_set.add(row_idx)
        
        # Update metrics
        stats['processed'] += 1
        stats['remaining'] = queue.qsize()
        stats['total_time'] += row_time
        stats['avg_time'] = stats['total_time'] / stats['processed']
        
        # Batch write checkpoint & Excel to disk
        if stats['processed'] % config.BATCH_SIZE == 0:
            stats['worker_statuses'][worker_id] = "Saving batch checkpoint..."
            excel_manager.update_status_sheet(
                processed=stats['processed'],
                remaining=stats['remaining'],
                success=stats['success'],
                failure=stats['failed'],
                skipped=stats['skipped'],
                start_time=stats['start_time'],
                avg_time=stats['avg_time'],
                emails=stats['emails_found'],
                phones=stats['phones_found']
            )
            await excel_manager.save_async()
            save_checkpoint(checkpoint_set)
            
        stats['worker_statuses'][worker_id] = "Idle"
        queue.task_done()

async def main():
    global checkpoint_set
    
    print("Initializing components...")
    setup_logging()
    
    try:
        excel = ExcelManager(config.EXCEL_FILEPATH)
        excel.load()
    except Exception as e:
        print(f"Failed to load Excel file: {e}")
        return

    # Load checkpoint
    checkpoint_set = load_checkpoint()
    
    try:
        rows_to_process = excel.get_unprocessed_rows()
    except Exception as e:
        print(f"Error reading Excel rows: {e}")
        return

    # Filter out already checkpointed rows
    unprocessed_rows = [r for r in rows_to_process if r not in checkpoint_set]
    total_rows = len(unprocessed_rows)
    
    if total_rows == 0:
        print("No missing or unprocessed records found. Exiting.")
        return

    # Populate stats
    stats['total'] = total_rows
    stats['remaining'] = total_rows
    stats['start_time'] = time.time()
    stats['worker_statuses'] = ["Pending"] * config.WORKER_COUNT

    print(f"Found {total_rows} unprocessed records. Initializing Browser...")
    browser = BrowserManager()
    
    try:
        await browser.start()
        
        # Populate Queue
        queue = asyncio.Queue()
        for r in unprocessed_rows:
            queue.put_nowait(r)
            
        # Spawn Workers
        worker_tasks = []
        for w_id in range(config.WORKER_COUNT):
            task = asyncio.create_task(worker(w_id, queue, browser, excel))
            worker_tasks.append(task)
            
        # Spawn Dashboard
        dashboard_task = asyncio.create_task(render_dashboard())
        
        # Wait for all workers to finish processing
        await asyncio.gather(*worker_tasks)
        
        # Clean up dashboard task
        dashboard_task.cancel()
        
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("\n[INFO] Graceful shutdown initiated. Saving progress...")
    except Exception as e:
        print(f"\n[ERROR] An unexpected error occurred: {e}")
        logging.exception(f"Unexpected error: {e}")
    finally:
        print("\nSaving final batch and status sheet...")
        try:
            excel.update_status_sheet(
                processed=stats['processed'],
                remaining=stats['remaining'],
                success=stats['success'],
                failure=stats['failed'],
                skipped=stats['skipped'],
                start_time=stats['start_time'],
                avg_time=stats['avg_time'],
                emails=stats['emails_found'],
                phones=stats['phones_found']
            )
            # Sync save to ensure it finishes during shutdown
            excel.save()
            save_checkpoint(checkpoint_set)
        except Exception as e:
            print(f"Failed to save final status: {e}")
            
        print("Closing browser...")
        try:
            await browser.stop()
        except:
            pass
        print("Done.")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nProcess interrupted. Safe shutdown complete.")
