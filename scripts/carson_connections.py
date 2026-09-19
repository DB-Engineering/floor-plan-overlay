import csv
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

# --- CONFIGURATION ---
FILE_PATH = "/usr/local/google/home/aadalen/Documents/floor-plan-overlay/resource_files/carson_command_inputs_9-18-2026.csv"
MAX_WORKERS = 20  # Adjust this based on the service's QPS limits

# ANSI color codes for terminal output
GREEN_CHECK = "\033[92m✓\033[0m"
RED_X = "\033[91m✗\033[0m"

# Thread lock to ensure clean console printing
print_lock = threading.Lock()

def process_single_row(row_num, row):
    source_id = row['source_external_id'].strip()
    target_id = row['target_external_id'].strip()
    full_asset_path = row['full_asset_path'].strip()
    
    # 1. Skip and fail if either ID is missing or NULL
    if not source_id or source_id.upper() == 'NULL' or not target_id or target_id.upper() == 'NULL':
        return {
            "success": False,
            "row_num": row_num,
            "asset": full_asset_path,
            "error": "Skipped: source_external_id or target_external_id is NULL/empty"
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
        # Run subprocess
        result = subprocess.run(
            command, 
            capture_output=True, 
            text=True, 
            check=False
        )
        
        combined_output = result.stdout + result.stderr
        
        # 2. Evaluate success
        if result.returncode == 0 and "type: CONTAINS" in combined_output:
            return {"success": True, "row_num": row_num, "asset": full_asset_path}
        elif "INVALID_ARGUMENT" in combined_output and "Connection already exists" in combined_output:
            return {"success": True, "row_num": row_num, "asset": full_asset_path}
        else:
            return {
                "success": False, 
                "row_num": row_num, 
                "asset": full_asset_path, 
                "error": combined_output.strip()
            }
            
    except FileNotFoundError:
        return {
            "success": False, 
            "row_num": row_num, 
            "asset": full_asset_path, 
            "error": "'stubby' command not found. Are you in the right environment?"
        }
    except Exception as e:
        return {
            "success": False, 
            "row_num": row_num, 
            "asset": full_asset_path, 
            "error": str(e)
        }

def run_stubby_commands_parallel(input_file_path):
    successful_runs = []
    failed_runs = []
    
    # Read all rows into memory first so we can feed them to the executor
    tasks = []
    with open(input_file_path, mode='r', encoding='utf-8') as file:
        reader = csv.DictReader(file, delimiter=',')
        for row_num, row in enumerate(reader, start=1):
            tasks.append((row_num, row))
            
    total_tasks = len(tasks)
    print(f"Loaded {total_tasks} rows. Starting execution with {MAX_WORKERS} parallel workers...\n")

    # Execute in parallel
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        # Submit all tasks to the thread pool
        future_to_row = {executor.submit(process_single_row, num, row): num for num, row in tasks}
        
        # Process them as they complete
        for future in as_completed(future_to_row):
            result = future.result()
            
            with print_lock:
                if result["success"]:
                    successful_runs.append(result["asset"])
                    print(f"[{result['row_num']}/{total_tasks}] {GREEN_CHECK} {result['asset']}")
                else:
                    failed_runs.append({
                        "asset": result["asset"],
                        "error": result["error"]
                    })
                    print(f"[{result['row_num']}/{total_tasks}] {RED_X} {result['asset']}")

    # --- Print Summary ---
    print("\n" + "="*40)
    print("Execution Summary")
    print("="*40)
    print(f"Total Attempted: {total_tasks}")
    print(f"Successful:      {len(successful_runs)}")
    print(f"Failed:          {len(failed_runs)}")
    
    if failed_runs:
        print("\n--- Failed Details (First 50) ---")
        # Only print the first 50 to avoid flooding the terminal if thousands fail
        for fail in failed_runs[:50]:
            print(f"Asset: {fail['asset']} | Error: {fail['error']}")
        if len(failed_runs) > 50:
            print(f"...and {len(failed_runs) - 50} more errors.")

if __name__ == "__main__":
    run_stubby_commands_parallel(FILE_PATH)