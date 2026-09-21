import csv
import subprocess
import threading
import datetime
import os
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed

# --- CONFIGURATION ---
FILE_PATH = input("Enter file path for carson command inputs: ")
MAX_WORKERS = 20        # Adjust this based on the service's QPS limits
BATCH_SIZE = 5000       # How many commands to run before cleaning temp files & saving
ISOLATED_TMP = "/tmp/stubby_batch_logs" # Isolated folder to trap stubby's logs

# Dynamically resolve the path to the 'resource_files' folder relative to this script
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, '..', 'resource_files'))

# ANSI color codes for terminal output
GREEN_CHECK = "\033[92m✓\033[0m"
RED_X = "\033[91m✗\033[0m"

# Thread lock to ensure clean console printing
print_lock = threading.Lock()

def setup_isolated_tmp():
    """Creates a fresh, empty temp directory for the current batch."""
    if os.path.exists(ISOLATED_TMP):
        shutil.rmtree(ISOLATED_TMP, ignore_errors=True)
    os.makedirs(ISOLATED_TMP, exist_ok=True)

def process_single_row(row_num, row, custom_env):
    source_id = row.get('source_external_id', '').strip()
    target_id = row.get('target_external_id', '').strip()
    full_asset_path = row.get('full_asset_path', '').strip()
    equipment_name = row.get('equipment_name', '').strip()
    space_id = row.get('space_id', '').strip()
    
    # Fallbacks for empty strings
    display_asset = full_asset_path if full_asset_path else "null"
    display_equipment = equipment_name if equipment_name else "Unknown"
    display_space = space_id if space_id else "Unknown"
    
    if not source_id or source_id.upper() == 'NULL' or not target_id or target_id.upper() == 'NULL':
        return {
            "success": False,
            "row_num": row_num,
            "asset": display_asset,
            "equipment_name": display_equipment,
            "space_id": display_space,
            "error": "Skipped: source_external_id or target_external_id is NULL/empty",
            "is_null_skip": True
        }
    
    payload = (
        f'connection:{{type:CONTAINS, strength:1, is_active:true, '
        f'source_external_id:{{id:"{source_id}",namespace:FACILITIES}}, '
        f'target_external_id:{{id:"{target_id}",namespace:CDM}}}}'
    )
    
    command = [
        "stubby", 
        "call", 
        "blade:rews-physical-asset-service-prod", 
        "PhysicalAssetService.CreateConnection", 
        payload
    ]
    
    try:
        # Pass the custom environment variables to force stubby into our temp folder
        result = subprocess.run(
            command, 
            capture_output=True, 
            text=True, 
            check=False,
            env=custom_env
        )
        
        combined_output = result.stdout + result.stderr
        
        if result.returncode == 0 and "type: CONTAINS" in combined_output:
            return {"success": True, "row_num": row_num, "asset": display_asset, "equipment_name": display_equipment, "space_id": display_space}
        elif "INVALID_ARGUMENT" in combined_output and "Connection already exists" in combined_output:
            return {"success": True, "row_num": row_num, "asset": display_asset, "equipment_name": display_equipment, "space_id": display_space}
        else:
            clean_error = combined_output.strip().replace('\n', ' ').replace('\r', ' ')
            return {
                "success": False, 
                "row_num": row_num, 
                "asset": display_asset, 
                "equipment_name": display_equipment,
                "space_id": display_space,
                "error": clean_error,
                "is_null_skip": False
            }
            
    except Exception as e:
        return {
            "success": False, 
            "row_num": row_num, 
            "asset": display_asset, 
            "equipment_name": display_equipment,
            "space_id": display_space,
            "error": str(e).replace('\n', ' '),
            "is_null_skip": False
        }

def run_stubby_commands_parallel(input_file_path):
    # Read all rows into memory 
    all_tasks = []
    with open(input_file_path, mode='r', encoding='utf-8') as file:
        reader = csv.DictReader(file, delimiter=',')
        for row_num, row in enumerate(reader, start=1):
            all_tasks.append((row_num, row))
            
    total_tasks = len(all_tasks)
    
    # Ensure the results directory exists
    os.makedirs(RESULTS_DIR, exist_ok=True)
    
    # Create the CSV Export file and write the header once
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    export_filename = os.path.join(RESULTS_DIR, f"failed_assets_{timestamp}.csv")
    
    with open(export_filename, mode='w', newline='', encoding='utf-8') as export_file:
        writer = csv.DictWriter(export_file, fieldnames=["asset", "equipment_name", "space_id", "error"])
        writer.writeheader()
        
    print(f"Loaded {total_tasks} rows.")
    print(f"Failures will be appended in real-time to: {export_filename}")
    print(f"Starting execution in batches of {BATCH_SIZE} with {MAX_WORKERS} workers...\n")

    # Global counters
    total_successful = 0
    total_null_skips = 0
    total_actual_errors = 0
    completed_count = 0

    # Chunk the tasks into batches
    batches = [all_tasks[i:i + BATCH_SIZE] for i in range(0, total_tasks, BATCH_SIZE)]
    
    for batch_idx, batch in enumerate(batches, start=1):
        # 1. Create a fresh temp directory for this batch
        setup_isolated_tmp()
        
        # 2. Setup the environment variables to trap logs in our temp dir
        custom_env = os.environ.copy()
        custom_env["TMPDIR"] = ISOLATED_TMP
        
        batch_failed_exports = []
        
        # 3. Run the batch
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            future_to_row = {executor.submit(process_single_row, num, row, custom_env): num for num, row in batch}
            
            for future in as_completed(future_to_row):
                result = future.result()
                completed_count += 1
                
                with print_lock:
                    if result["success"]:
                        total_successful += 1
                        print(f"[{completed_count}/{total_tasks}] {GREEN_CHECK} {result['asset']}")
                    else:
                        # Add ALL failures to the export list
                        batch_failed_exports.append({
                            "asset": result["asset"],
                            "equipment_name": result["equipment_name"],
                            "space_id": result["space_id"],
                            "error": result["error"]
                        })
                        
                        # Just update the terminal counters separately
                        if result.get("is_null_skip", False):
                            total_null_skips += 1
                        else:
                            total_actual_errors += 1
                            
                        print(f"[{completed_count}/{total_tasks}] {RED_X} {result['asset']}")
        
        # 4. Save this batch's errors (including NULL skips) to the CSV right away
        if batch_failed_exports:
            with open(export_filename, mode='a', newline='', encoding='utf-8') as export_file:
                writer = csv.DictWriter(export_file, fieldnames=["asset", "equipment_name", "space_id", "error"])
                writer.writerows(batch_failed_exports)
                
        # 5. Wipe the temp directory so it doesn't fill up the drive
        shutil.rmtree(ISOLATED_TMP, ignore_errors=True)

    # --- Print Final Summary ---
    print("\n" + "="*40)
    print("Final Execution Summary")
    print("="*40)
    print(f"Total Attempted: {total_tasks}")
    print(f"Successful:      {total_successful}")
    print(f"NULL Skips:      {total_null_skips} (Exported)")
    print(f"Actual Errors:   {total_actual_errors} (Exported)")
    print(f"\nAll error details have been exported to: {export_filename}")

if __name__ == "__main__":
    run_stubby_commands_parallel(FILE_PATH)