import csv
import subprocess
import threading
import datetime
import os
import shutil
import glob
from decimal import Decimal, InvalidOperation
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    import openpyxl
except ImportError:
    print("Error: The 'openpyxl' module is required for Excel export/import.")
    print("Please install it using: pip install openpyxl")
    exit(1)

# --- CONFIGURATION ---
MAX_WORKERS = 20        # Adjust this based on the service's QPS limits
BATCH_SIZE = 5000       # How many commands to run before cleaning temp files & saving
ISOLATED_TMP = "/tmp/stubby_batch_logs" # Isolated folder to trap stubby's logs

# Dynamically resolve paths relative to this script
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, '..', 'resource_files'))
CSV_INPUT_FILE = os.path.join(RESULTS_DIR, 'carson_commands.csv')

# ID columns are always kept as plain-integer text (never numbers)
ID_COLUMNS = ("source_external_id", "target_external_id")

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


def find_latest_report():
    """Finds the most recent Excel report to resume from, if it exists."""
    exact_match = os.path.join(RESULTS_DIR, 'carson_asset_report.xlsx')
    if os.path.exists(exact_match):
        return exact_match

    search_pattern = os.path.join(RESULTS_DIR, 'carson_asset_report_*.xlsx')
    files = glob.glob(search_pattern)
    if not files:
        return None

    return max(files, key=os.path.getmtime)


def normalize_id(value):
    """Turns '1.46E+19', '123.0' or a numeric cell into a plain integer string.
    Anything else (e.g. 'rooms/123', 'NULL', '0123') is returned unchanged."""
    if value is None:
        return ""
    if isinstance(value, float):
        value = Decimal(value)  # exact value, no repr rounding
    text = str(value).strip()
    if not any(c in text for c in ".eE"):
        return text
    try:
        d = Decimal(text)
    except InvalidOperation:
        return text
    if d.is_finite() and d == d.to_integral_value():
        return format(d.to_integral_value(), "f")
    return text


def equipment_space_key(row):
    """Identifies a unique asset by its (equipment_name, space_id) pair."""
    return (
        str(row.get('equipment_name') or '').strip(),
        str(row.get('space_id') or '').strip(),
    )


def columns_match(csv_row, report_row):
    """Checks if non-identifier columns match between CSV and report."""
    if str(csv_row.get('fullassetpath') or '').strip() != str(report_row.get('fullassetpath') or '').strip():
        return False
    if str(csv_row.get('namespace') or '').strip() != str(report_row.get('namespace') or '').strip():
        return False
    if normalize_id(csv_row.get('source_external_id')) != normalize_id(report_row.get('source_external_id')):
        return False
    if normalize_id(csv_row.get('target_external_id')) != normalize_id(report_row.get('target_external_id')):
        return False
    return True


def has_valid_ids(row):
    """True if both IDs are present and not the literal string NULL."""
    source_id = normalize_id(row.get('source_external_id'))
    target_id = normalize_id(row.get('target_external_id'))
    return (bool(source_id) and source_id.upper() != 'NULL'
            and bool(target_id) and target_id.upper() != 'NULL')


def detect_delimiter(path):
    """Returns '\\t' if the CSV header looks tab-separated, otherwise ','."""
    with open(path, mode='r', encoding='utf-8-sig', newline='') as f:
        header_line = f.readline()
    return '\t' if header_line.count('\t') > header_line.count(',') else ','


def load_csv_rows():
    """Reads every row from the commands CSV as a dict of stripped strings."""
    delimiter = detect_delimiter(CSV_INPUT_FILE)
    rows = []
    converted = 0
    # 'utf-8-sig' safely strips any hidden byte-order marks
    with open(CSV_INPUT_FILE, mode='r', encoding='utf-8-sig', newline='') as f:
        for row in csv.DictReader(f, delimiter=delimiter):
            cleaned = {k: ("" if v is None else str(v).strip()) for k, v in row.items() if k is not None}
            for col in ID_COLUMNS:
                if col in cleaned:
                    fixed = normalize_id(cleaned[col])
                    converted += fixed != cleaned[col]
                    cleaned[col] = fixed
            rows.append(cleaned)
    if converted:
        print(f"Converted {converted} CSV IDs from scientific/decimal notation to plain integers.")
    return rows


def read_sheet_rows(wb, sheet_name):
    """Reads a sheet into a list of dicts (all values as strings, None -> '')."""
    rows = []
    if sheet_name not in wb.sheetnames:
        return rows

    ws = wb[sheet_name]
    headers = [cell.value for cell in ws[1]] if ws.max_row > 0 else []
    if headers and any(headers):
        for row in ws.iter_rows(min_row=2, values_only=True):
            if any(row):
                row_dict = dict(zip(headers, row))
                row_dict = {
                    k: (normalize_id(v) if k in ID_COLUMNS else ("" if v is None else str(v)))
                    for k, v in row_dict.items()
                }
                rows.append(row_dict)
    return rows


def load_tasks():
    """Loads CSV first, reconciles with the latest Excel report using (equipment_name, space_id)."""
    csv_available = os.path.exists(CSV_INPUT_FILE)
    if not csv_available:
        print(f"Error: Required CSV file '{CSV_INPUT_FILE}' was not found.")
        print(f"Please ensure your input file is in {RESULTS_DIR}")
        exit(1)

    print(f"Loading commands from: {CSV_INPUT_FILE}")
    csv_rows = load_csv_rows()

    report_input_file = find_latest_report()
    previously_successful = []
    tasks_to_run = []
    updated_count = 0

    if report_input_file:
        print(f"Found existing report: {report_input_file}")
        print("Reconciling CSV rows with previous successful and failed assets...")
        wb = openpyxl.load_workbook(report_input_file, data_only=True)

        success_rows = read_sheet_rows(wb, "Successful Assets")
        failed_rows = read_sheet_rows(wb, "Failed Assets")

        success_map = {equipment_space_key(r): r for r in success_rows}
        failed_map = {equipment_space_key(r): r for r in failed_rows}

        new_assets_count = 0
        ignored_invalid = 0

        for row in csv_rows:
            key = equipment_space_key(row)

            if key in success_map:
                report_row = success_map[key]
                if not columns_match(row, report_row):
                    # Update report row data to match CSV
                    report_row.update(row)
                    updated_count += 1
                # Successful rows stay successful and are not re-run
                previously_successful.append(report_row)

            elif key in failed_map:
                report_row = failed_map[key]
                if not columns_match(row, report_row):
                    report_row.update(row)
                    updated_count += 1
                # Failed assets get retried using the updated CSV row data
                tasks_to_run.append(row)

            else:
                # Does not exist in either tab (New asset)
                if not has_valid_ids(row):
                    ignored_invalid += 1
                    continue
                tasks_to_run.append(row)
                new_assets_count += 1

        print(f"Processed {len(csv_rows)} CSV rows.")
        print(f" - Carried over successful assets: {len(previously_successful)}")
        print(f" - Queued assets for run/retry: {len(tasks_to_run)}")
        print(f" - New assets found: {new_assets_count}")
        print(f" - Updated rows (data mismatches fixed): {updated_count}")
        if ignored_invalid:
            print(f" - Ignored new CSV rows with NULL/empty source or target IDs: {ignored_invalid}")
        print()

    else:
        print("No existing Excel report found. Running all valid CSV rows.")
        for row in csv_rows:
            if has_valid_ids(row):
                tasks_to_run.append(row)
        print(f"Loaded {len(tasks_to_run)} total assets to process.\n")

    return previously_successful, tasks_to_run, updated_count


def process_single_row(row_num, row, custom_env):
    source_id = normalize_id(row.get('source_external_id'))
    target_id = normalize_id(row.get('target_external_id'))
    namespace = str(row.get('namespace') or '').strip()

    full_asset_path = str(row.get('fullassetpath') or '').strip()
    equipment_name = str(row.get('equipment_name') or '').strip()
    space_id = str(row.get('space_id') or '').strip()

    display_asset = full_asset_path if full_asset_path else "null"

    base_result = {
        "row_num": row_num,
        "source_external_id": source_id,
        "target_external_id": target_id,
        "namespace": namespace,
        "fullassetpath": full_asset_path,
        "equipment_name": equipment_name,
        "space_id": space_id,
        "display_asset": display_asset,
        "error": ""
    }

    if not source_id or source_id.upper() == 'NULL' or not target_id or target_id.upper() == 'NULL':
        base_result.update({
            "success": False,
            "error": "Skipped: source_external_id or target_external_id is NULL/empty",
            "is_null_skip": True
        })
        return base_result

    if not namespace or namespace.upper() == 'NULL':
        base_result.update({
            "success": False,
            "error": "Skipped: namespace is NULL/empty",
            "is_null_skip": True
        })
        return base_result

    payload = (
        f'connection:{{type:CONTAINS, strength:1, is_active:true, '
        f'source_external_id:{{id:"{source_id}",namespace:FACILITIES}}, '
        f'target_external_id:{{id:"{target_id}",namespace:{namespace}}}}}'
    )

    command = [
        "stubby",
        "call",
        "blade:rews-physical-asset-service-prod",
        "PhysicalAssetService.CreateConnection",
        payload
    ]

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            env=custom_env
        )

        combined_output = result.stdout + result.stderr

        if result.returncode == 0 and "type: CONTAINS" in combined_output:
            base_result.update({"success": True})
            return base_result
        elif "INVALID_ARGUMENT" in combined_output and "Connection already exists" in combined_output:
            base_result.update({"success": True})
            return base_result
        else:
            clean_error = combined_output.strip().replace('\n', ' ').replace('\r', ' ')
            base_result.update({
                "success": False,
                "error": clean_error,
                "is_null_skip": False
            })
            return base_result

    except Exception as e:
        base_result.update({
            "success": False,
            "error": str(e).replace('\n', ' '),
            "is_null_skip": False
        })
        return base_result


def run_stubby_commands_parallel():
    os.makedirs(RESULTS_DIR, exist_ok=True)

    # 1. Load tasks dynamically with the new CSV-first reconciliation logic
    previously_successful, tasks_to_run, updated_count = load_tasks()

    all_tasks = [(i + 1, row) for i, row in enumerate(tasks_to_run)]
    total_tasks = len(all_tasks)

    # 2. Set up the new Excel Spreadsheet
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    export_filename = os.path.join(RESULTS_DIR, f"carson_asset_report_{timestamp}.xlsx")

    wb = openpyxl.Workbook()
    ws_success = wb.active
    ws_success.title = "Successful Assets"
    ws_failed = wb.create_sheet("Failed Assets")

    headers = ["fullassetpath", "equipment_name", "space_id", "source_external_id", "target_external_id", "namespace", "error"]
    ws_success.append(headers)
    ws_failed.append(headers)

    # Write previously successful assets into the new report
    for row in previously_successful:
        ws_success.append([row.get(h, "") for h in headers])

    wb.save(export_filename)

    if total_tasks == 0:
        print("No remaining tasks to run. Exiting.")
        print("\n" + "=" * 45)
        print("Final Execution Summary")
        print("=" * 45)
        print(f"Previously Successful: {len(previously_successful)}")
        print(f"Total Updated Rows:    {updated_count}")
        print(f"Spreadsheet saved successfully to: {export_filename}")
        return

    print(f"Results will be appended in real-time to: {export_filename}")
    print(f"Starting execution in batches of {BATCH_SIZE} with {MAX_WORKERS} workers...\n")

    total_successful = 0
    total_null_skips = 0
    total_actual_errors = 0
    completed_count = 0

    batches = [all_tasks[i:i + BATCH_SIZE] for i in range(0, total_tasks, BATCH_SIZE)]

    for batch_idx, batch in enumerate(batches, start=1):
        setup_isolated_tmp()

        custom_env = os.environ.copy()
        custom_env["TMPDIR"] = ISOLATED_TMP

        batch_successes = []
        batch_failures = []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            future_to_row = {executor.submit(process_single_row, num, row, custom_env): num for num, row in batch}

            for future in as_completed(future_to_row):
                result = future.result()
                completed_count += 1

                row_data = [result.get(h, "") for h in headers]

                with print_lock:
                    if result["success"]:
                        total_successful += 1
                        batch_successes.append(row_data)
                        print(f"[{completed_count}/{total_tasks}] {GREEN_CHECK} {result['display_asset']}")
                    else:
                        batch_failures.append(row_data)
                        if result.get("is_null_skip", False):
                            total_null_skips += 1
                        else:
                            total_actual_errors += 1
                        print(f"[{completed_count}/{total_tasks}] {RED_X} {result['display_asset']}")

        for row_data in batch_successes:
            ws_success.append(row_data)
        for row_data in batch_failures:
            ws_failed.append(row_data)

        wb.save(export_filename)
        shutil.rmtree(ISOLATED_TMP, ignore_errors=True)

    # --- Print Final Summary ---
    print("\n" + "=" * 45)
    print("Final Execution Summary")
    print("=" * 45)
    print(f"Previously Successful: {len(previously_successful)}")
    print(f"Total Attempted Now:   {total_tasks}")
    print(f"Newly Successful:      {total_successful}")
    print(f"NULL Skips:            {total_null_skips}")
    print(f"Actual Errors:         {total_actual_errors}")
    print(f"Total Updated Rows:    {updated_count}")
    print(f"\nSpreadsheet saved successfully to: {export_filename}")


if __name__ == "__main__":
    run_stubby_commands_parallel()