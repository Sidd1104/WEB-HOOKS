import openpyxl
from openpyxl.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet
import os
import shutil
import time
import asyncio
from typing import Dict, Any, List, Optional, Tuple
import config

class ExcelManager:
    def __init__(self, filepath: str):
        self.filepath = filepath
        self.autosave_filepath = filepath.replace(".xlsx", "_autosave.xlsx")
        self.filepath_to_save = filepath
        self.wb: Optional[Workbook] = None
        self.ws: Optional[Worksheet] = None
        self.headers: Dict[str, int] = {}
        self.pending_updates: List[Tuple[int, dict]] = []
        
    def load(self):
        """Loads the Excel workbook, checking for autosave recovery first."""
        # Autosave recovery check
        if os.path.exists(self.autosave_filepath):
            print(f"\n[RECOVERY] Autosave file found at: {self.autosave_filepath}")
            # Try to copy it back to the main file path if the main file is closed
            try:
                shutil.copy(self.autosave_filepath, self.filepath)
                print("[RECOVERY] Successfully recovered and merged autosave file back into the main Excel file.")
                os.remove(self.autosave_filepath)
                self.filepath_to_save = self.filepath
            except PermissionError:
                print("[WARNING] Main Excel file is still open. Loading and saving directly to the autosave file instead...")
                self.filepath_to_save = self.autosave_filepath
            except Exception as e:
                print(f"[ERROR] Failed to merge autosave file: {e}")
                self.filepath_to_save = self.autosave_filepath
        else:
            self.filepath_to_save = self.filepath

        if not os.path.exists(self.filepath_to_save):
            # If main doesn't exist but filepath is main, raise error.
            # If autosave doesn't exist but filepath is autosave, copy main to autosave.
            if self.filepath_to_save == self.autosave_filepath and os.path.exists(self.filepath):
                shutil.copy(self.filepath, self.autosave_filepath)
            else:
                raise FileNotFoundError(f"Excel file not found at {self.filepath_to_save}.")

        self.wb = openpyxl.load_workbook(self.filepath_to_save)
        
        # Load the specific data worksheet by name, or fallback to the first non-Status sheet
        sheet_names = self.wb.sheetnames
        if "Investor Contacts" in sheet_names:
            self.ws = self.wb["Investor Contacts"]
        else:
            for name in sheet_names:
                if name != "Status":
                    self.ws = self.wb[name]
                    break
            else:
                self.ws = self.wb.active
        
        # Map headers (assuming row 1 has headers)
        self.headers.clear()
        for col_idx, cell in enumerate(self.ws[1], start=1):
            if cell.value:
                self.headers[str(cell.value).strip().lower()] = col_idx
                
    def _get_col_idx(self, col_name: str) -> Optional[int]:
        """Helper to get column index by approximate name."""
        col_name_lower = col_name.lower()
        if col_name_lower in self.headers:
            return self.headers[col_name_lower]
        for header, idx in self.headers.items():
            if col_name_lower in header:
                return idx
        return None

    def get_unprocessed_rows(self) -> List[int]:
        """Returns a list of row indices that are missing city, state, email, phone, or website."""
        if not self.ws:
            raise ValueError("Workbook not loaded.")
            
        city_col = self._get_col_idx("city")
        state_col = self._get_col_idx("state")
        email_col = self._get_col_idx("email")
        phone_col = self._get_col_idx("phone")
        website_col = self._get_col_idx("website") or self._get_col_idx("source")
        status_col = self._get_col_idx("status")
        
        rows_to_process = []
        
        # Determine the start row based on config (adding 1 because row 1 is the header)
        start_row = getattr(config, 'START_RECORD', 1) + 1
        max_records = getattr(config, 'MAX_RECORDS', 0)
        ignore_status = getattr(config, 'IGNORE_STATUS', False)
        
        for row_idx in range(start_row, self.ws.max_row + 1):
            if max_records and len(rows_to_process) >= max_records:
                break
                
            def _get(col):
                return self.ws.cell(row=row_idx, column=col).value if col else None
            
            if not ignore_status and status_col and _get(status_col) == "Processed":
                continue
                
            if not all([_get(city_col), _get(state_col), _get(email_col), _get(phone_col), _get(website_col)]):
                rows_to_process.append(row_idx)
                
        return rows_to_process
        
    def get_row_data(self, row_idx: int) -> Dict[str, str]:
        """Gets the data required for the prompt for a specific row."""
        npi_col = self._get_col_idx("npi")
        first_name_col = self._get_col_idx("first name")
        last_name_col = self._get_col_idx("last name")
        specialty_col = self._get_col_idx("specialty name")
        
        def _get_val(col_idx):
            if not col_idx:
                return ""
            val = self.ws.cell(row=row_idx, column=col_idx).value
            return str(val).strip() if val else ""
            
        return {
            "npi": _get_val(npi_col),
            "first_name": _get_val(first_name_col),
            "last_name": _get_val(last_name_col),
            "specialty": _get_val(specialty_col)
        }

    def update_row_in_memory(self, row_idx: int, city: Optional[str], state: Optional[str], email: Optional[str], phone: Optional[str], source_website: Optional[str]):
        """Updates the row in memory. Does not write to disk yet."""
        city_col = self._get_col_idx("city")
        state_col = self._get_col_idx("state")
        email_col = self._get_col_idx("email")
        phone_col = self._get_col_idx("phone")
        website_col = self._get_col_idx("website") or self._get_col_idx("source")
        
        if city_col and city:
            self.ws.cell(row=row_idx, column=city_col).value = city
            
        if state_col and state:
            self.ws.cell(row=row_idx, column=state_col).value = state
            
        if email_col and email:
            self.ws.cell(row=row_idx, column=email_col).value = email

        if phone_col and phone:
            self.ws.cell(row=row_idx, column=phone_col).value = phone
            
        if website_col and source_website:
            self.ws.cell(row=row_idx, column=website_col).value = source_website
            
        if not website_col and source_website:
            new_col_idx = self.ws.max_column + 1
            self.ws.cell(row=1, column=new_col_idx).value = "Source Website"
            self.headers["source website"] = new_col_idx
            self.ws.cell(row=row_idx, column=new_col_idx).value = source_website
            
    def mark_as_processed_in_memory(self, row_idx: int):
        """Marks a row as Processed in Status column in memory."""
        status_col = self._get_col_idx("status")
        if not status_col:
            new_col_idx = self.ws.max_column + 1
            self.ws.cell(row=1, column=new_col_idx).value = "Status"
            self.headers["status"] = new_col_idx
            status_col = new_col_idx
            
        self.ws.cell(row=row_idx, column=status_col).value = "Processed"

    def update_status_sheet(self, processed: int, remaining: int, success: int, failure: int, skipped: int, start_time: float, avg_time: float, emails: int, phones: int):
        """Updates or creates a separate Status worksheet with live statistics."""
        if not self.wb:
            return
            
        status_sheet_name = "Status"
        if status_sheet_name in self.wb.sheetnames:
            status_ws = self.wb[status_sheet_name]
        else:
            status_ws = self.wb.create_sheet(status_sheet_name, 0)
            
        # Clean old content
        status_ws.delete_rows(1, status_ws.max_row + 1)
        
        # Write headers
        status_ws.cell(row=1, column=1, value="Metric")
        status_ws.cell(row=1, column=2, value="Value")
        
        # Calculate rates
        total = processed + remaining
        comp_pct = (processed / total * 100) if total > 0 else 0.0
        elapsed = time.time() - start_time
        eta_str = "N/A"
        if processed > 0 and remaining > 0:
            eta_seconds = (elapsed / processed) * remaining
            eta_str = time.strftime("%H:%M:%S", time.gmtime(eta_seconds))
            
        metrics = [
            ("Processed Rows", processed),
            ("Remaining Rows", remaining),
            ("Success Rows", success),
            ("Failure Rows", failure),
            ("Skipped Rows", skipped),
            ("Emails Found", emails),
            ("Phones Found", phones),
            ("Completion Percentage", f"{comp_pct:.2f}%"),
            ("Start Time", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(start_time))),
            ("Current Time", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time()))),
            ("Average Time per Row", f"{avg_time:.2f}s"),
            ("Estimated Time Remaining (ETA)", eta_str),
        ]
        
        for idx, (m, v) in enumerate(metrics, start=2):
            status_ws.cell(row=idx, column=1, value=m)
            status_ws.cell(row=idx, column=2, value=v)

    async def save_async(self):
        """Saves the workbook asynchronously using a background thread."""
        if not self.wb:
            return

        loop = asyncio.get_event_loop()
        retries = 3
        while retries > 0:
            try:
                # Save to target path
                await loop.run_in_executor(None, self.wb.save, self.filepath_to_save)
                # If we successfully saved to the main file, and the autosave exists, delete it
                if self.filepath_to_save == self.filepath and os.path.exists(self.autosave_filepath):
                    try:
                        os.remove(self.autosave_filepath)
                    except:
                        pass
                break
            except PermissionError:
                # File is locked! Save to autosave instead to prevent data loss.
                print(f"\n[CRITICAL WARNING] Permission denied to write to {self.filepath_to_save}.")
                print(f"[INFO] Main Excel file is locked. Autosaving to {self.autosave_filepath} instead...")
                self.filepath_to_save = self.autosave_filepath
                retries -= 1
                await asyncio.sleep(2)
            except Exception as e:
                print(f"\n[ERROR] Failed to save Excel file: {e}")
                break

    def save(self):
        """Saves the workbook synchronously."""
        if not self.wb:
            return
        try:
            self.wb.save(self.filepath_to_save)
            if self.filepath_to_save == self.filepath and os.path.exists(self.autosave_filepath):
                try:
                    os.remove(self.autosave_filepath)
                except:
                    pass
        except PermissionError:
            print(f"\n[CRITICAL WARNING] Permission denied to write synchronously to {self.filepath_to_save}.")
            print(f"[INFO] Main Excel file is locked. Autosaving synchronously to {self.autosave_filepath}...")
            self.filepath_to_save = self.autosave_filepath
            try:
                self.wb.save(self.filepath_to_save)
            except Exception as e:
                print(f"[ERROR] Synchronous autosave failed: {e}")
        except Exception as e:
            print(f"[ERROR] Failed to synchronously save Excel file: {e}")
