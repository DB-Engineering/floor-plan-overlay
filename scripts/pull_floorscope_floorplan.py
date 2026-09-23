import argparse
from playwright.sync_api import sync_playwright
import os
import shutil
import logging
import re
import pandas as pd

FLOORSCOPE_URL_SUBSTRING = "floorscope"

def attach_to_floorscope_page(playwright):
    """Attach to the existing Floorscope tab in Chrome via CDP."""
    browser = None
    context = None
    page = None

    try:
        browser = playwright.chromium.connect_over_cdp("http://localhost:9222")
    except Exception as e:
        logging.error("Failed to connect to Chrome via CDP: %s", str(e))
        return None, None, None

    try:
        if not browser.contexts:
            logging.error("No browser contexts found after CDP connection.")
            return None, None, None
        context = browser.contexts[0]
    except Exception as e:
        logging.error("Failed accessing browser context: %s", str(e))
        return None, None, None

    try:
        pages = context.pages or []
        page = next((p for p in pages if FLOORSCOPE_URL_SUBSTRING in (p.url or "").lower()), None)
    except Exception as e:
        logging.error("Error while scanning context pages: %s", str(e))
        return None, None, None

    if page is None:
        logging.error("Floorscope tab not found — is it open and loaded?")
        return None, None, None

    return browser, context, page


def extract_and_save_svg(page, floor_name, output_dir, target_selector, stats):
    """Helper function to extract the SVG from the DOM, clean it, inject data, and save to disk."""
    try:
        target_svg = page.locator(target_selector).first
        target_svg.wait_for(state="attached", timeout=15000)
        page.wait_for_timeout(2500) # Brief stabilization for map rendering
        
        # NOTE: Using r''' here to treat the JS as a raw string and prevent Python SyntaxWarnings
        svg_data = target_svg.evaluate(r'''async el => {
            
            // --- 1. FAST IN-BROWSER SCRAPING ---
            // Find all rooms on the floor
            let spaces = document.querySelectorAll('g[floor-plan-space]');
            for (let i = 0; i < spaces.length; i++) {
                let space = spaces[i];
                let path = space.querySelector('path.floor-plan-space-path');
                if (!path) continue;

                // Dispatch a native click event to force Floorscope to open the side panel
                path.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));

                // Wait 40ms for Angular's change detection to render the HTML panel
                await new Promise(r => setTimeout(r, 40));

                // Hunt for the "Measured Area" header in the newly rendered panel
                let areaTh = Array.from(document.querySelectorAll('space-details th')).find(th => th.textContent.includes('Measured Area'));
                
                if (areaTh && areaTh.nextElementSibling) {
                    let area = areaTh.nextElementSibling.textContent.trim();
                    // Inject the data directly into the SVG elements so it survives the clone
                    space.setAttribute('data-measured-area', area);
                    path.setAttribute('data-measured-area', area);
                }
            }
            
            // Close the panel when we are done so it doesn't leave lingering artifacts
            let closeBtn = document.querySelector('space-details button[aria-label="close"]');
            if (closeBtn) {
                closeBtn.click();
                await new Promise(r => setTimeout(r, 40));
            }

            // --- 2. CLONE AND CLEAN SVG ---
            let originalSvg = el.closest('svg');
            if (!originalSvg) return null;
            let clone = originalSvg.cloneNode(true);
            
            if (!clone.getAttribute('xmlns')) {
                clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
            }
            
            let originalPaths = originalSvg.querySelectorAll('path, rect, circle, ellipse, line, polyline, polygon');
            let clonedPaths = clone.querySelectorAll('path, rect, circle, ellipse, line, polyline, polygon');
            
            // Inline computed styles to preserve geometric shapes
            for (let i = 0; i < originalPaths.length; i++) {
                let orig = originalPaths[i];
                let cln = clonedPaths[i];
                let style = window.getComputedStyle(orig);
                
                let fill = style.getPropertyValue('fill');
                let stroke = style.getPropertyValue('stroke');
                let strokeWidth = style.getPropertyValue('stroke-width');
                let opacity = style.getPropertyValue('opacity');
                
                if (fill && fill !== 'none') cln.setAttribute('fill', fill);
                if (stroke && stroke !== 'none') cln.setAttribute('stroke', stroke);
                if (strokeWidth && strokeWidth !== 'none') cln.setAttribute('stroke-width', strokeWidth);
                if (opacity && opacity !== '1') cln.setAttribute('opacity', opacity);
                
                if (!cln.hasAttribute('stroke') && (!cln.hasAttribute('fill') || cln.getAttribute('fill') === 'none')) {
                    cln.setAttribute('stroke', '#333333');
                    cln.setAttribute('stroke-width', '1');
                    cln.setAttribute('vector-effect', 'non-scaling-stroke');
                }
            }
            
            // STRIP OUT VISUAL TEXT LABELS to leave a clean blank floor plan
            let textNodes = clone.querySelectorAll('foreignObject, text');
            textNodes.forEach(node => node.remove());

            // Serialize to XML
            let serializer = new XMLSerializer();
            return {
                svg: serializer.serializeToString(clone)
            };
        }''')
        
        if not svg_data or not svg_data.get('svg'):
            raise Exception("Extracted SVG content is empty.")
        
        svg_content = svg_data['svg']
        svg_content = re.sub(r'\s_ng[a-zA-Z0-9\-]+(?:="[^"]*")?', '', svg_content)
        svg_content = re.sub(r'<!---->', '', svg_content)

        # Save directly as an SVG file using the floor name
        safe_floor_name = floor_name.replace("/", "-").replace(" ", "_")
        
        # Defensive check: Strip .svg if it already exists so we don't end up with .svg.svg
        safe_floor_name = re.sub(r'\.svg$', '', safe_floor_name, flags=re.IGNORECASE)
        
        file_name = f"{safe_floor_name}.svg"
        file_path = os.path.join(output_dir, file_name)
        
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(svg_content)
                
        print(f"     -> Raw SVG saved: {file_name}")
        
    except Exception as e:
        error_msg = str(e)
        logging.warning("Failed extracting SVG for %s: %s", floor_name, error_msg)
        print(f"     -> Failed to extract SVG for {floor_name}: {error_msg}")
        stats["status"] = "failed_extraction"
        stats["error_msg"] = error_msg


def process_floor(page, floor_name, output_dir, current_idx=None, total_floors=None):
    """Navigates directly to the floor URL, extracts SVG, and returns stats."""
    url = f"https://floorscope.googleplex.com/{floor_name}"
    
    # Format the progress indicator if provided
    progress_str = f" ({current_idx}/{total_floors})" if current_idx and total_floors else ""
    
    print(f"\n{'='*50}\nProcessing Floor{progress_str}: {floor_name}\nURL: {url}\n{'='*50}")

    stats = {
        "floor_name": floor_name,
        "status": "success",
        "error_msg": None
    }

    try:
        # Navigate directly to the floor URL
        page.goto(url, timeout=30000)
        page.wait_for_load_state("domcontentloaded", timeout=15000)
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception as e:
        logging.warning("[%s] Page stabilization/load incomplete: %s", floor_name, str(e))
        print(f" -> Warning during load: {str(e)}")
        stats["status"] = "failed_load"
        stats["error_msg"] = str(e)
        return stats

    target_selector = "svg.floor-plan-interactive"
    
    # Check if the map loaded
    try:
        page.wait_for_selector(target_selector, state="attached", timeout=15000)
    except Exception as e:
        print(f" -> Main floor plan SVG canvas not found for {floor_name} within timeout. Skipping.")
        stats["status"] = "no_floor_data"
        stats["error_msg"] = "Main floor plan SVG canvas not found."
        return stats

    # Extract the SVG
    extract_and_save_svg(page, floor_name, output_dir, target_selector, stats)

    return stats


def print_summary(summary_data):
    """Prints a formatted report of successes and failures."""
    
    total_processed = len(summary_data)
    successful = [s for s in summary_data if s["status"] == "success"]
    failed_load = [s for s in summary_data if s["status"] == "failed_load"]
    no_data = [s for s in summary_data if s["status"] == "no_floor_data"]
    failed_extract = [s for s in summary_data if s["status"] == "failed_extraction"]
    
    total_successful = len(successful)
    total_failed = len(failed_load) + len(no_data) + len(failed_extract)
    
    # Calculate success rate
    if total_processed > 0:
        success_rate = (total_successful / total_processed) * 100
    else:
        success_rate = 0.0

    print(f"\n\n{'='*60}")
    print(" EXECUTION SUMMARY ")
    print(f"{'='*60}")
    print(f"Total Unique Floors Processed : {total_processed}")
    print(f"Successful SVGs Generated     : {total_successful}")
    print(f"Failed Extractions            : {total_failed}")
    print(f"Extraction Success Rate       : {success_rate:.1f}%")
    print(f"{'='*60}")

    if total_failed > 0:
        print("\n--- FAILURES & WARNINGS ---")
        
        if failed_load:
            print(f"\n[!] URLs Failed to Load ({len(failed_load)}):")
            for f in failed_load:
                print(f"    - {f['floor_name']} (Error: {f['error_msg']})")
                
        if no_data:
            print(f"\n[!] No Floor Data or Map Canvas Found ({len(no_data)}):")
            for f in no_data:
                print(f"    - {f['floor_name']}")
                
        if failed_extract:
            print(f"\n[!] SVG Extraction Failures ({len(failed_extract)}):")
            for f in failed_extract:
                # Truncate error message if it's crazy long
                err = f['error_msg']
                short_err = err if len(err) < 80 else err[:77] + "..."
                print(f"    - {f['floor_name']} -> {short_err}")
    else:
        print("\n[✓] All processed floors succeeded without errors.")
        
    print(f"{'='*60}\n")


def main():
    # Define primary paths based on script location
    script_dir = os.path.dirname(os.path.abspath(__file__))
    mappings_file_path = os.path.abspath(os.path.join(script_dir, "..", "resource_files", "manual_mappings.xlsx"))
    output_dir = os.path.abspath(os.path.join(script_dir, "..", "floorscope_svgs"))

    parser = argparse.ArgumentParser(description="Extract Floor Plans from Floorscope based on an Excel list.")
    parser.add_argument(
        "--single_floor_pull", 
        type=str,
        choices=["true", "false", "True", "False"],
        default="false",
        help="Set to 'true' to extract the SVG from the currently open tab without navigating or reading spreadsheets."
    )
    
    args = parser.parse_args()

    # Enforce mapping file existence if not running in single pull mode
    if args.single_floor_pull.lower() != 'true' and not os.path.exists(mappings_file_path):
        parser.error(f"Required mapping file not found at: {mappings_file_path}")

    # Setup Logging
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s [%(levelname)s] %(message)s"
    )

    # Completely remove the old output directory if it exists to avoid mixing data
    # (Skip this if we are just pulling a single floor, so we don't wipe existing data)
    if args.single_floor_pull.lower() != 'true':
        if os.path.exists(output_dir):
            print(f"Clearing old data from {output_dir}...")
            shutil.rmtree(output_dir)
        
    # Recreate a fresh, empty directory (or ensure it exists for single pulls)
    os.makedirs(output_dir, exist_ok=True)

    floors_to_process = []

    # Skip spreadsheet parsing completely if running a single pull
    if args.single_floor_pull.lower() != 'true':
        try:
            df = pd.read_excel(mappings_file_path)
            
            # Ensure the correct mapping column exists
            if 'floorscope_mapping' not in df.columns:
                raise ValueError("The spreadsheet must contain a column named 'floorscope_mapping'.")
                
            # Filter out blacklisted/TBD rows based on execute_mapping (if the column exists)
            if 'execute_mapping' in df.columns:
                invalid_executes = ['no', 'blacklist', 'tbd']
                df = df[~df['execute_mapping'].astype(str).str.strip().str.lower().isin(invalid_executes)]
                
            # Extract unique values from the floorscope_mapping column
            raw_mappings = df['floorscope_mapping'].dropna().astype(str).str.strip().unique().tolist()
            
            # Filter out dashes, blanks, and blacklists directly inside floorscope_mapping
            invalid_mappings = ['-', 'blacklist', 'tbd', 'nan', 'none', '']
            floors_to_process = [m for m in raw_mappings if m.lower() not in invalid_mappings]
            
            print(f"Found {len(floors_to_process)} unique floors to process from the mapping file.")
            
        except ValueError as ve:
            print(f"Error reading Excel file: {str(ve)}")
            return
        except Exception as e:
            print(f"Error reading Excel file. Make sure it is a valid spreadsheet. Details: {str(e)}")
            return

    # Track overall summary metrics and retries
    execution_summary = []
    floors_to_retry = []

    # Attach and Execute
    try:
        with sync_playwright() as p:
            browser, context, page = attach_to_floorscope_page(p)
            if not page:
                print("Could not attach to the Floorscope tab. Make sure Chrome is running with --remote-debugging-port=9222 and an authenticated Floorscope page is open.")
                return
            
            print(f"Successfully attached to Chrome.")

            # --- SINGLE FLOOR PULL MODE ---
            if args.single_floor_pull.lower() == 'true':
                print(f"\n{'='*60}")
                print(f" SINGLE FLOOR PULL MODE ")
                print(f"{'='*60}")
                
                # Derive the floor name directly from the current URL
                current_url = page.url
                # Get the last segment of the URL and strip out hashes/queries
                floor_name_from_url = current_url.rstrip('/').split('/')[-1].split('#')[0].split('?')[0]
                
                if not floor_name_from_url or floor_name_from_url == "floorscope.googleplex.com":
                    floor_name_from_url = "manual_extract"
                    
                print(f"Current URL: {current_url}")
                print(f"Derived Floor Name: {floor_name_from_url}")
                
                stats = {
                    "floor_name": floor_name_from_url,
                    "status": "success",
                    "error_msg": None
                }
                
                target_selector = "svg.floor-plan-interactive"
                try:
                    page.wait_for_selector(target_selector, state="attached", timeout=15000)
                    extract_and_save_svg(page, floor_name_from_url, output_dir, target_selector, stats)
                    if stats["status"] == "success":
                        print("\n[✓] Single floor extracted successfully.")
                    else:
                        print(f"\n[!] Extraction failed: {stats['error_msg']}")
                except Exception as e:
                    print(f"\n[!] Main floor plan SVG canvas not found. Make sure the floor plan is fully loaded. Error: {str(e)}")
                    
                return # End the script after a single pull

            # --- BATCH SPREADSHEET PULL MODE ---
            total_floors = len(floors_to_process)
            for i, target_f_name in enumerate(floors_to_process, 1):
                # Standard processing
                stats = process_floor(page, target_f_name, output_dir, current_idx=i, total_floors=total_floors)
                execution_summary.append(stats)
                
                # If there were any errors, mark for retry
                if stats["status"] != "success":
                    floors_to_retry.append(target_f_name)
            
            # --- RETRY PASS ---
            if floors_to_retry:
                print(f"\n\n{'='*60}")
                print(f" RETRYING {len(floors_to_retry)} FAILED FLOORS ")
                print(f"{'='*60}")
                
                total_retries = len(floors_to_retry)
                for i, target_f_name in enumerate(floors_to_retry, 1):
                    # Rerun the processing logic
                    retry_stats = process_floor(page, target_f_name, output_dir, current_idx=i, total_floors=total_retries)
                    
                    # Replace the old stats in our execution summary with the new results
                    for idx, old_stats in enumerate(execution_summary):
                        if old_stats["floor_name"] == target_f_name:
                            execution_summary[idx] = retry_stats
                            break

            # Print the final summary report
            print_summary(execution_summary)

    except Exception as e:
        logging.critical("Fatal uncaught exception in main(): %s", str(e))
        print(f"\nFatal Error: {str(e)}")

if __name__ == "__main__":
    main()