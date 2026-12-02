# Floor Plan Scraping and Alignment Pipeline

This project contains an end-to-end Python workflow that extracts SVG floor plans from Building Management Systems (BMS) and Floorscope, mathematically aligns them, maps equipment zones to architectural rooms, and generates an interactive HTML viewer for validation. Here is a visual representation of the workflow: 

## Prerequisites & Installation

- **Python:** 3.8 or higher
- **Network:** Access to Bay Area ALC BMS servers and Floorscope

**1. Install Python Dependencies**  
Install all required packages using the provided `requirements.txt` file:
```bash
pip install -r requirements.txt
```

Install the Playwright browser binaries:

```bash
playwright install
```

## Global Setup: Chrome in Debug Mode

Because the BMS and Floorscope require multi-factor authentication, the scrapers do **not** launch isolated Playwright browser windows. Instead, they connect to a locally running Google Chrome session using the Chrome DevTools Protocol (CDP).

To ensure the SVG floor plans render and display correctly in Floorscope, Chrome must be launched with specific flags that force-enable hardware acceleration and WebGL. The command also uses a temporary user data directory (`--user-data-dir`) to launch a clean debug session without interfering with your normal Chrome profile.

**Before running Step 1 or Step 2**, launch Chrome via your terminal using the command below (Linux):

```bash
google-chrome --remote-debugging-port=9222 --user-data-dir=/tmp/floorscope-debug --ignore-gpu-blocklist --enable-webgl --disable-gpu-driver-bug-workarounds --use-gl=angle --use-angle=swiftshader

```

Once the isolated Chrome window opens, navigate to your target BMS server and Floorscope in separate tabs and ensure you are logged into both. Leave these tabs open while executing the pipeline scripts.

## Pipeline Stages

### Step 1: BMS SVG Scraper

Crawls a predefined list of WebCTRL BMS servers, automatically switching servers, injecting credentials, and extracting SVGs using their raw floor names. 

**Usage:**

```bash
python3 pull_bms_floorplan.py
```

*(For a full crawl, you will be prompted for your BMS credentials securely in the terminal. This allows the script to switch between servers autonomously. If doing a single floor pull, credentials are not required.)*

**Inputs:**

- `--single_floor_pull` *(Optional)*: Controls whether the script crawls all servers or just extracts the page you are currently viewing.
  - `true`: The script will immediately extract the SVG from your active Chrome tab and exit. It **will not** ask for credentials, **will not** wipe existing data, and **will not** update the `floor_list.xlsx` file.
  - `false` (or omitted): The script performs a full multi-server crawl. This is the default behavior.

**Outputs:**

- `../bms_svgs/`: A sibling directory created outside your `scripts` folder containing the cleaned `<Building_Code>-<Raw_Floor_Name>.svg` files. **Note: On a full crawl (`--single_floor_pull false`), this directory is completely wiped and recreated to prevent mixing old and new data.**
- `floor_list.xlsx`: A single-column Excel file containing the exact file names of all successfully extracted SVGs. *(Note: Roofs, empty floors, and errors are safely ignored and excluded from this list).*

### Step 2: Floorscope SVG Extractor

Connects to an active Chrome session of Floorscope, navigates to the floors listed in your mapping file, extracts the cleaned SVG data, and automatically clicks through rooms to scrape and inject square footage metadata (`Measured Area`).

**Usage:**

```bash
python3 pull_floorscope_floorplan.py
```

*(Note: On a full batch pull, the script automatically reads from `../resource_files/manual_mappings.xlsx`. It will completely bypass extraction for a floor if `execute_mapping` or `floorscope_mapping` is set to `NO`, `blacklist`, `TBD`, or `-`.)*

**Inputs:**

- `--single_floor_pull` *(Optional)*: Controls whether the script processes a full batch from the mapping file or just extracts the page you are currently viewing.
  - `true`: The script will immediately extract the SVG from your currently active Floorscope tab without navigating elsewhere. It **will not** wipe the output directory to safely preserve your existing files.
  - `false` (or omitted): The script performs a full batch pull. It automatically loads `manual_mappings.xlsx` from the `../resource_files/` directory and builds its extraction queue by grabbing every unique value from the `floorscope_mapping` column. This is the default behavior.

**Outputs:**

- `../floorscope_svgs/`: A directory containing the cleaned `{clean_floor_name}.svg` files. These output SVGs contain custom `data-measured-area` attributes embedded directly into the room paths. **Note: On a full batch pull (`--single_floor_pull false`), this directory is completely wiped before starting to prevent mixing old and new data.**

### Step 3: Floor Plan Alignment, Mapping & Viewer Generation

Performs mathematical geometry calculations on the polygons to align the BMS and Floorscope SVGs, calculate area overlaps, and link BMS equipment zones to specific architectural rooms. 

This script has been updated to automatically filter out ALC WebCTRL artifacts (e.g., abandoned 10x10 diamond shapes, cloned polygons, and "Unknown" dummy zones). It also automatically generates the master interactive viewer upon completion.

**Usage:**

```bash
python scripts/unify_floorplans.py [--target_floor US-MTV-47-1] [--overlap_overrides /path/to/overlap_overrides.xlsx]
```

**Command Line Arguments:**

- `--target_floor` *(Optional)*: A specific floor identifier to process (e.g., `US-MTV-47-1`). If omitted, the script processes all valid pairs found in the directories.
- `--overlap_overrides` *(Optional)*: Path to an Excel file used to override the default 50% overlap mapping logic for specific Room Classes. The file should contain two columns: `space_class` and `overlap_threshold` (e.g., `desk` | `40%`). If a space class is not found in the file, it gracefully falls back to the default `50%`.

**Resource Files (Automatically Loaded):**
The script dynamically maps from the project root to automatically pull resources from their respective directories. It looks for the following Excel files in the `resource_files/` directory:
- `manual_mappings.xlsx`: Overrides automatic file pairing, redirects BMS identifiers to specific FloorScope SVGs, or blacklists specific floors from processing (using `BLACKLIST` or `NO` in the `execute_mapping` column).
- `all_alignments.xlsx`: Contains manual alignment transforms (translation, scaling, rotation). If a floor is found here, it bypasses automatic alignment.

**Outputs (Saved to `/interactive_floor_plans/`):**

- `{floor_name}.html`: Standalone, interactive HTML files for each matched floor.
- `viewer.html`: The master interface for browsing your mapped floor plans, featuring a searchable dropdown, sequential navigation, and manual alignment controls.
- `master_mapping_report.xlsx`: The final structured database of equipment-to-room mappings. Includes columns for `percentage_of_space_served`, `space_class`, and `area_sq_ft`. Also contains a tab listing any unmapped BMS files.
- `all_alignments_data.js`: A Javascript payload of calculated transforms allowing the frontend viewer to read, modify, and export updated manual alignments.

### Step 4: Export Mappings to PLX

Exports all asset <-> room mappings to PLX for downstream usage.

**Usage:**

- Overwrite the data found in this [spreadsheet](https://docs.google.com/spreadsheets/d/17B4Ru1MR46KXT62hKSm3IzWh1c7djA-NqsRuGs-lRtA/edit?resourcekey=0-R_4i1PuhX1k0NtKKY2Q0tw&gid=0#gid=0) with the data from the "PLX Export" tab of the [master\_mapping\_report.xlsx](https://www.google.com/search?q=./interactive_floor_plans/master_mapping_report.xlsx)
- Run this [script](https://plx.corp.google.com/scripts2/script_9f._cb33cc_5ebe_460f_a983_7dd7931685fa) to update the PLX table

### Step 5: Access Mappings in PLX

Query this PLX table to view asset <-> room mappings: carson_users.asset_equipment_mapping

### Step 6: Build Commands for Addition to Carson

In order to propagate this data to Carson, CLI commands must be run on the cloudtop.
- Run this [script](https://plx.corp.google.com/scripts2/script_37._12a654_1197_4e9e_98a1_b8077ec8dd63) to generate a .CSV file containing the information needed to run the CLI commands on your cloudtop.
- Once the query is finished, download the results and move the file to the cloudtop.

### Step 7: Run Carson CLI Commands

Reads the exported CSV from Step 6 and executes parallel `stubby` CLI calls on your Cloudtop to create `CONTAINS` asset-to-space connections in Carson (`blade:rews-physical-asset-service-prod`).

The script runs in batches (20 concurrent workers, 5,000 commands per batch by default) while isolating and cleaning temporary `stubby` logs between batches. Existing connections (`Connection already exists`) are safely treated as successful, and rows with missing or `NULL` IDs or namespaces are skipped.

**Usage:**

```bash
python3 scripts/<script_name>.py
```

*(Note: Must be run on a Cloudtop with `stubby` access and `openpyxl` installed. Place the CSV downloaded in Step 6 at `../resource_files/carson_commands.csv` before running. Concurrency and batch size can be adjusted via `MAX_WORKERS` and `BATCH_SIZE` at the top of the script.)*

**Inputs (Automatically Loaded from `../resource_files/`):**

- `carson_commands.csv`: The comma- or tab-separated file exported from Step 6 containing `fullassetpath`, `equipment_name`, `space_id`, `source_external_id`, `target_external_id`, and `namespace`. Scientific/decimal IDs (e.g., `1.46E+19`) are automatically normalized to plain integer strings.
- `carson_asset_report.xlsx` / `carson_asset_report_*.xlsx` *(Optional)*: If a previous report exists, the script automatically resumes by reconciling against it using `(equipment_name, space_id)`—carrying over successful assets (updating any changed metadata), retrying failed assets, and running valid new assets.

**Outputs (Saved to `../resource_files/`):**

- `carson_asset_report_<YYYYMMDD_HHMMSS>.xlsx`: A timestamped Excel report updated after each batch with two tabs: `Successful Assets` (carried-over and newly created connections) and `Failed Assets` (skipped `NULL` rows and errors with full error messages).

### Step 8: Push new mappings to external viewer

Upload the `interactive_floor_plans` directory to this [site](https://x20.corp.google.com/teams/000-db-engineering)

View the public-facing site [here](https://000-db-engineering.teams.x20web.corp.google.com/interactive_floor_plans/viewer.html)