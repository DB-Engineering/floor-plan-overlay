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


def extract_and_save_svg(page, original_floor_name, target_floor_name, output_dir, target_selector, stats):
    """Helper function to extract the SVG from the DOM, clean it, and save to disk."""
    try:
        target_svg = page.locator(target_selector).first
        target_svg.wait_for(state="attached", timeout=15000)
        page.wait_for_timeout(2500) # Brief stabilization for map rendering
        
        # NOTE: Using r''' here to treat the JS as a raw string and prevent Python SyntaxWarnings
        svg_data = target_svg.evaluate(r'''el => {
            let originalSvg = el.closest('svg');
            if (!originalSvg) return null;
            let clone = originalSvg.cloneNode(true);
            
            if (!clone.getAttribute('xmlns')) {
                clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
            }
            
            let originalPaths = originalSvg.querySelectorAll('path, rect, circle, ellipse, line, polyline, polygon');
            let clonedPaths = clone.querySelectorAll('path, rect, circle, ellipse, line, polyline, polygon');
            
            // 1. Inline computed styles to preserve geometric shapes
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
            
            // 2. STRIP OUT VISUAL TEXT LABELS to leave a clean blank floor plan
            let textNodes = clone.querySelectorAll('foreignObject, text');
            textNodes.forEach(node => node.remove());

            // 3. Serialize to XML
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

        # Save directly as an SVG file using the TARGET floor name (Floorscope mapping)
        safe_floor_name = target_floor_name.replace("/", "-").replace(" ", "_")
        
        # Defensive check: Strip .svg if it already exists so we don't end up with .svg.svg
        safe_floor_name = re.sub(r'\.svg$', '', safe_floor_name, flags=re.IGNORECASE)
        
        file_name = f"{safe_floor_name}.svg"
        file_path = os.path.join(output_dir, file_name)
        
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(svg_content)
                
        print(f"     -> Raw SVG saved: {file_name}")
        
    except Exception as e:
        error_msg = str(e)
        logging.warning("Failed extracting SVG for %s: %s", original_floor_name, error_msg)
        print(f"     -> Failed to extract SVG for {original_floor_name}: {error_msg}")
        stats["status"] = "failed_extraction"
        stats["error_msg"] = error_msg


def process_floor(page, original_floor_name, target_floor_name, output_dir, current_idx=None, total_floors=None):
    """Navigates directly to the mapped floor URL, extracts SVG, and returns stats."""
    url = f"https://floorscope.googleplex.com/{target_floor_name}"
    
    # Format the progress indicator if provided
    progress_str = f" ({current_idx}/{total_floors})" if current_idx and total_floors else ""
    
    # Clean the original floor name just for comparison so the output logs look clean
    display_original = re.sub(r'^bms_', '', original_floor_name)
    display_original = re.sub(r'\.svg$', '', display_original, flags=re.IGNORECASE)
    
    if display_original != target_floor_name:
        print(f"\n{'='*50}\nProcessing Floor{progress_str}: {original_floor_name}\n(Mapped to: {target_floor_name})\nURL: {url}\n{'='*50}")
    else:
        print(f"\n{'='*50}\nProcessing Floor{progress_str}: {original_floor_name}\nURL: {url}\n{'='*50}")

    stats = {
        "floor_name": original_floor_name,
        "mapped_target": target_floor_name if display_original != target_floor_name else "",
        "status": "success",
        "error_msg": None
    }

    try:
        # Navigate directly to the floor URL
        page.goto(url, timeout=30000)
        page.wait_for_load_state("domcontentloaded", timeout=15000)
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception as e:
        logging.warning("[%s] Page stabilization/load incomplete: %s", original_floor_name, str(e))
        print(f" -> Warning during load: {str(e)}")
        stats["status"] = "failed_load"
        stats["error_msg"] = str(e)
        return stats

    target_selector = "svg.floor-plan-interactive"
    
    # Check if the map loaded
    try:
        page.wait_for_selector(target_selector, state="attached", timeout=15000)
    except Exception as e:
        print(f" -> Main floor plan SVG canvas not found for {target_floor_name} within timeout. Skipping.")
        stats["status"] = "no_floor_data"
        stats["error_msg"] = "Main floor plan SVG canvas not found."
        return stats

    # Extract the SVG
    extract_and_save_svg(page, original_floor_name, target_floor_name, output_dir, target_selector, stats)

    return stats


def print_summary(summary_data):
    """Prints a formatted report of successes and failures."""
    
    total_floors_in_list = len(summary_data)
    skipped = [s for s in summary_data if s["status"] == "skipped"]
    successful = [s for s in summary_data if s["status"] == "success"]
    failed_load = [s for s in summary_data if s["status"] == "failed_load"]
    no_data = [s for s in summary_data if s["status"] == "no_floor_data"]
    failed_extract = [s for s in summary_data if s["status"] == "failed_extraction"]
    mapped_count = len([s for s in summary_data if s["mapped_target"] and s["status"] != "skipped"])
    
    total_skipped = len(skipped)
    total_processed = total_floors_in_list - total_skipped
    total_successful = len(successful)
    total_failed = len(failed_load) + len(no_data) + len(failed_extract)
    
    # Calculate success rate (only counting processed floors)
    if total_processed > 0:
        success_rate = (total_successful / total_processed) * 100
    else:
        success_rate = 0.0

    print(f"\n\n{'='*60}")
    print(" EXECUTION SUMMARY ")
    print(f"{'='*60}")
    print(f"Total Floors in List        : {total_floors_in_list}")
    print(f"Floors Skipped (NO/TBD)     : {total_skipped}")
    print(f"Total Floors Processed      : {total_processed}")
    print(f"Manual Mappings Used        : {mapped_count}")
    print(f"Successful SVGs Generated   : {total_successful}")
    print(f"Failed Extractions          : {total_failed}")
    print(f"Extraction Success Rate     : {success_rate:.1f}%")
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
    parser = argparse.ArgumentParser(description="Extract Floor Plans from Floorscope based on an Excel list of floor names.")
    parser.add_argument(
        "--floor_list", 
        type=str, 
        required=False, 
        help="Path to the Excel file containing the 'floor_name' column. Required unless --single_floor_pull is true."
    )
    
    parser.add_argument(
        "--manual_mappings", 
        type=str, 
        required=False, 
        help="Optional path to an Excel file containing 'floor_name', 'floorscope_mapping', and 'execute_mapping' columns."
    )
    
    parser.add_argument(
        "--generate_extraction_results", 
        type=str,
        choices=["true", "false", "True", "False"],
        default="false",
        help="Set to 'true' to generate the floorscope_extraction_results.xlsx summary file."
    )

    parser.add_argument(
        "--single_floor_pull", 
        type=str,
        choices=["true", "false", "True", "False"],
        default="false",
        help="Set to 'true' to extract the SVG from the currently open tab without navigating or reading spreadsheets."
    )
    
    args = parser.parse_args()

    # Enforce --floor_list requirement manually if not running in single pull mode
    if args.single_floor_pull.lower() != 'true' and not args.floor_list:
        parser.error("--floor_list is required unless --single_floor_pull is set to 'true'.")

    # Setup Logging
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s [%(levelname)s] %(message)s"
    )

    # Output directory for raw SVGs
    output_dir = "./floorscope_svgs"
    
    # Completely remove the old directory if it exists to avoid mixing data
    # (Skip this if we are just pulling a single floor, so we don't wipe existing data)
    if args.single_floor_pull.lower() != 'true':
        if os.path.exists(output_dir):
            print(f"Clearing old data from {output_dir}...")
            shutil.rmtree(output_dir)
        
    # Recreate a fresh, empty directory (or ensure it exists for single pulls)
    os.makedirs(output_dir, exist_ok=True)

    mappings = {}
    floors = []

    # Skip spreadsheet parsing completely if running a single pull
    if args.single_floor_pull.lower() != 'true':
        # 1. Load Manual Mappings (if provided)
        if args.manual_mappings:
            try:
                df_map = pd.read_excel(args.manual_mappings)
                required_cols = ['floor_name', 'floorscope_mapping', 'execute_mapping']
                
                if not all(col in df_map.columns for col in required_cols):
                    print(f"Warning: manual_mappings file must contain {required_cols} columns. Proceeding without mappings.")
                else:
                    for _, row in df_map.iterrows():
                        if pd.isna(row['floor_name']):
                            continue
                            
                        raw_name = str(row['floor_name']).strip()
                        fs_name = str(row['floorscope_mapping']).strip()
                        execute_val = str(row['execute_mapping']).strip()
                        
                        # Create a clean key to perfectly match the format found in floor_list.xlsx
                        clean_key = re.sub(r'^bms_', '', raw_name)
                        clean_key = re.sub(r'\.svg$', '', clean_key, flags=re.IGNORECASE)
                        
                        # If mapping is a dash or empty, use the clean key so it searches properly if executed
                        if fs_name.lower() in ['-', 'nan', 'none', '']:
                            fs_name = clean_key
                            
                        mapping_data = {
                            'target': fs_name,
                            'execute': execute_val
                        }
                        
                        mappings[clean_key] = mapping_data
                        mappings[raw_name] = mapping_data
                        
                    print(f"Loaded {len(mappings)} potential target URL mappings from {args.manual_mappings}")
            except Exception as e:
                print(f"Error reading manual_mappings file: {str(e)}")
                return

        # 2. Read the Main Floor List
        try:
            df = pd.read_excel(args.floor_list)
            if 'floor_name' not in df.columns:
                raise ValueError("The spreadsheet must contain a column named 'floor_name'.")
                
            # Drop empty rows and get a list of unique floors
            floors = df['floor_name'].dropna().astype(str).unique().tolist()
            print(f"Found {len(floors)} floors to process.")
            
        except ValueError as ve:
            print(f"Error reading Excel file: {str(ve)}")
            return
        except Exception as e:
            print(f"Error reading Excel file. Make sure it is a valid spreadsheet. Details: {str(e)}")
            return

    # Track overall summary metrics and retries
    execution_summary = []
    floors_to_retry = []

    # 3. Attach and Execute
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
                    extract_and_save_svg(page, floor_name_from_url, floor_name_from_url, output_dir, target_selector, stats)
                    if stats["status"] == "success":
                        print("\n[✓] Single floor extracted successfully.")
                    else:
                        print(f"\n[!] Extraction failed: {stats['error_msg']}")
                except Exception as e:
                    print(f"\n[!] Main floor plan SVG canvas not found. Make sure the floor plan is fully loaded. Error: {str(e)}")
                    
                return # End the script after a single pull

            # --- BATCH SPREADSHEET PULL MODE ---
            total_floors = len(floors)
            for i, floor_name in enumerate(floors, 1):
                f_name = floor_name.strip()
                
                # Create a clean version of the name to use as a fallback URL search
                clean_name = re.sub(r'^bms_', '', f_name)
                clean_name = re.sub(r'\.svg$', '', clean_name, flags=re.IGNORECASE)
                
                # Look for matching mapping configuration
                mapping_data = mappings.get(f_name) or mappings.get(clean_name)
                
                if mapping_data:
                    target_f_name = mapping_data['target']
                    execute_flag = mapping_data['execute'].lower()
                else:
                    target_f_name = clean_name
                    execute_flag = "yes"
                
                # Check for Skips: 'NO', 'blacklist', or 'TBD' (in either column)
                skip_reason = None
                if execute_flag in ["no", "blacklist", "tbd"]:
                    skip_reason = f"execute_mapping='{mapping_data['execute']}'"
                elif target_f_name.lower() in ["tbd", "blacklist"]:
                    skip_reason = f"floorscope_mapping='{target_f_name}'"
                
                if skip_reason:
                    progress_str = f" ({i}/{total_floors})"
                    print(f"\n{'='*50}\nSkipping Floor{progress_str}: {f_name}\n(Reason: {skip_reason})\n{'='*50}")
                    
                    execution_summary.append({
                        "floor_name": f_name,
                        "mapped_target": target_f_name if target_f_name != clean_name else "",
                        "status": "skipped",
                        "error_msg": f"Skipped ({skip_reason})"
                    })
                    continue
                
                # Standard processing
                stats = process_floor(page, f_name, target_f_name, output_dir, current_idx=i, total_floors=total_floors)
                execution_summary.append(stats)
                
                # If there were any errors, mark for retry
                if stats["status"] not in ["success", "skipped"]:
                    floors_to_retry.append((f_name, target_f_name))
            
            # --- RETRY PASS ---
            if floors_to_retry:
                print(f"\n\n{'='*60}")
                print(f" RETRYING {len(floors_to_retry)} FAILED FLOORS ")
                print(f"{'='*60}")
                
                total_retries = len(floors_to_retry)
                for i, (f_name, target_f_name) in enumerate(floors_to_retry, 1):
                    # Rerun the processing logic
                    retry_stats = process_floor(page, f_name, target_f_name, output_dir, current_idx=i, total_floors=total_retries)
                    
                    # Replace the old stats in our execution summary with the new results
                    for idx, old_stats in enumerate(execution_summary):
                        if old_stats["floor_name"] == f_name:
                            execution_summary[idx] = retry_stats
                            break
            
            # --- GENERATE EXCEL EXPORT SUMMARY ---
            if args.generate_extraction_results.lower() == 'true':
                export_data = []
                for stats in execution_summary:
                    if stats["status"] == "success":
                        pull_status = "YES"
                    elif stats["status"] == "skipped":
                        pull_status = "SKIPPED"
                    else:
                        pull_status = "NO"
                        
                    export_data.append({
                        "floor_name": stats["floor_name"],
                        "mapped_to": stats["mapped_target"],
                        "successful_svg_pull": pull_status,
                        "error_reason": stats["error_msg"] if stats["status"] not in ["success", "skipped"] else ""
                    })

                if export_data:
                    df_export = pd.DataFrame(export_data)
                    export_file_path = os.path.join(output_dir, "floorscope_extraction_results.xlsx")
                    df_export.to_excel(export_file_path, index=False)
                    print(f"\n[+] Detailed floor extraction results saved to: {export_file_path}")
            else:
                print("\n[i] Excel results summary generation skipped (--generate_extraction_results is not set to true).")

            # Print the final summary report
            print_summary(execution_summary)

    except Exception as e:
        logging.critical("Fatal uncaught exception in main(): %s", str(e))
        print(f"\nFatal Error: {str(e)}")

if __name__ == "__main__":
    main()