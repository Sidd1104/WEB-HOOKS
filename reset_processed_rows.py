import openpyxl
import os
import shutil
import config
from excel import ExcelManager

def cleanup():
    filepath = config.EXCEL_FILEPATH
    if not os.path.exists(filepath):
        print(f"Excel file not found at {filepath}")
        return

    # 1. Create a backup
    backup_path = filepath.replace(".xlsx", "_backup.xlsx")
    print(f"Creating backup at {backup_path}...")
    shutil.copy(filepath, backup_path)
    print("Backup created successfully.")

    # 2. Load excel manager
    excel = ExcelManager(filepath)
    excel.load()
    
    status_col = excel._get_col_idx("status")
    email_col = excel._get_col_idx("email")
    phone_col = excel._get_col_idx("phone")
    
    if not all([status_col, email_col, phone_col]):
        print("Error: Could not locate Status, Email, or Phone columns.")
        return

    # 3. Identify and reset rows
    reset_count = 0
    start_row = getattr(config, 'START_RECORD', 1) + 1
    
    print(f"Scanning rows starting from index {start_row}...")
    for row_idx in range(start_row, excel.ws.max_row + 1):
        status_val = excel.ws.cell(row=row_idx, column=status_col).value
        email_val = excel.ws.cell(row=row_idx, column=email_col).value
        phone_val = excel.ws.cell(row=row_idx, column=phone_col).value
        
        # Clean values to check if they are empty
        email_clean = str(email_val).strip() if email_val else ""
        phone_clean = str(phone_val).strip() if phone_val else ""
        
        if status_val == "Processed" and not email_clean and not phone_clean:
            excel.ws.cell(row=row_idx, column=status_col).value = "active"
            reset_count += 1
            if reset_count <= 10:
                name_data = excel.get_row_data(row_idx)
                print(f"  Resetting Row {row_idx}: {name_data['first_name']} {name_data['last_name']}")
                
    if reset_count > 10:
        print(f"  ... and {reset_count - 10} more rows.")
        
    if reset_count > 0:
        print(f"Saving changes for {reset_count} reset rows...")
        excel.save()
        print("Excel sheet updated successfully!")
    else:
        print("No rows needed to be reset.")

if __name__ == "__main__":
    cleanup()
