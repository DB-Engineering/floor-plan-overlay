import argparse
from playwright.sync_api import sync_playwright
import os
import logging
import re
import math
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
    """Helper function to extract the SVG from the DOM, inject the compass, and save to disk."""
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

            // 3. EXTRACT COMPASS ROTATION
            let rotationDeg = 0;
            let compassIcon = document.querySelector('.compass-icon');
            if (compassIcon) {
                let transform = compassIcon.style.transform || window.getComputedStyle(compassIcon).transform;
                let matchRad = transform.match(/rotate\(([-\d.]+)rad\)/);
                if (matchRad) {
                    rotationDeg = parseFloat(matchRad[1]) * (180 / Math.PI);
                } else {
                    let matchDeg = transform.match(/rotate\(([-\d.]+)deg\)/);
                    if (matchDeg) {
                        rotationDeg = parseFloat(matchDeg[1]);
                    }
                }
            }

            // 4. EXTRACT VIEWBOX (for compass placement scaling)
            let vbX = 0, vbY = 0, vbW = 1000, vbH = 1000;
            let viewBox = clone.getAttribute('viewBox');
            if (viewBox) {
                let pts = viewBox.split(/[ ,]+/).filter(Boolean);
                if (pts.length === 4) {
                    vbX = parseFloat(pts[0]);
                    vbY = parseFloat(pts[1]);
                    vbW = parseFloat(pts[2]);
                    vbH = parseFloat(pts[3]);
                }
            } else {
                let w = clone.getAttribute('width');
                let h = clone.getAttribute('height');
                if (w) vbW = parseFloat(w);
                if (h) vbH = parseFloat(h);
            }

            // 5. Serialize to XML
            let serializer = new XMLSerializer();
            return {
                svg: serializer.serializeToString(clone),
                rotation: rotationDeg,
                vbX: vbX,
                vbY: vbY,
                vbW: vbW,
                vbH: vbH
            };
        }''')
        
        if not svg_data or not svg_data.get('svg'):
            raise Exception("Extracted SVG content is empty.")
        
        svg_content = svg_data['svg']
        svg_content = re.sub(r'\s_ng[a-zA-Z0-9\-]+(?:="[^"]*")?', '', svg_content)
        svg_content = re.sub(r'<!---->', '', svg_content)

        # --- INJECT COMPASS INDICATOR INTO SVG ---
        vb_x = svg_data['vbX']
        vb_y = svg_data['vbY']
        vb_w = svg_data['vbW']
        rotation = svg_data['rotation']
        
        # Scale compass dynamically based on viewBox size (assumes ~1000 is baseline)
        compass_scale = vb_w / 1000.0 if vb_w > 0 else 1.0
        
        # Position compass at the top right corner with padding
        cx = vb_x + vb_w - (60 * compass_scale)
        cy = vb_y + (60 * compass_scale)
        
        compass_svg = f'''
<!-- Compass Indicator -->
<g class="floorscope-compass" transform="translate({cx}, {cy}) scale({compass_scale})">
    <circle cx="0" cy="0" r="40" fill="#ffffff" stroke="#6c757d" stroke-width="2"/>
    <g transform="rotate({rotation})">
        <!-- North/South Needles -->
        <polygon points="-8,0 0,-25 8,0" fill="#d32f2f"/>
        <polygon points="-8,0 0,25 8,0" fill="#9e9e9e"/>
        <circle cx="0" cy="0" r="3" fill="#333333"/>
        <!-- 'N' Label, counter-rotated so it always stays upright -->
        <text x="0" y="-33" font-size="14" font-family="sans-serif" font-weight="bold" fill="#343a40" text-anchor="middle" dominant-baseline="middle" transform="rotate({-rotation}, 0, -33)">N</text>
    </g>
</g>
</svg>'''

        # Replace the closing SVG tag with the compass markup + the closing tag
        svg_content = re.sub(r'</svg>\s*$', compass_svg, svg_content, flags=re.IGNORECASE)

        # Save directly as an SVG file
        safe_floor_name = floor_name.replace("/", "-").replace(" ", "_")
        file_name = f"floorscope_{safe_floor_name}.svg"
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
    
    total_floors = len(summary_data)
    successful = [s for s in summary_data if s["status"] == "success"]
    failed_load = [s for s in summary_data if s["status"] == "failed_load"]
    no_data = [s for s in summary_data if s["status"] == "no_floor_data"]
    failed_extract = [s for s in summary_data if s["status"] == "failed_extraction"]
    
    total_successful = len(successful)
    total_failed = len(failed_load) + len(no_data) + len(failed_extract)
    
    # Calculate success rate
    if total_floors > 0:
        success_rate = (total_successful / total_floors) * 100
    else:
        success_rate = 0.0

    print(f"\n\n{'='*60}")
    print(" EXECUTION SUMMARY ")
    print(f"{'='*60}")
    print(f"Total Floors Processed      : {total_floors}")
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
        print("\n[✓] 100% Success! No errors encountered.")
        
    print(f"{'='*60}\n")


def main():
    parser = argparse.ArgumentParser(description="Extract Floor Plans from Floorscope based on an Excel list of floor names.")
    parser.add_argument(
        "--floor_list", 
        type=str, 
        required=True, 
        help="Path to the Excel file containing the 'floor_name' column."
    )
    
    parser.add_argument(
        "--generate_extraction_results", 
        type=str,
        choices=["true", "false", "True", "False"],
        default="false",
        help="Set to 'true' to generate the floorscope_extraction_results.xlsx summary file."
    )
    
    args = parser.parse_args()

    # Setup Logging (File output removed to prevent log generation)
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s [%(levelname)s] %(message)s"
    )

    # Output directory for raw SVGs
    output_dir = "./floorscope_svgs"
    os.makedirs(output_dir, exist_ok=True)

    # Read the Excel file - Reads the first sheet by default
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

    # Attach and execute
    try:
        with sync_playwright() as p:
            browser, context, page = attach_to_floorscope_page(p)
            if not page:
                print("Could not attach to the Floorscope tab. Make sure Chrome is running with --remote-debugging-port=9222 and an authenticated Floorscope page is open.")
                return
            
            print(f"Successfully attached to Chrome.")

            # --- FIRST PASS ---
            total_floors = len(floors)
            for i, floor_name in enumerate(floors, 1):
                f_name = floor_name.strip()
                stats = process_floor(page, f_name, output_dir, current_idx=i, total_floors=total_floors)
                execution_summary.append(stats)
                
                # If there were any errors, mark for retry
                if stats["status"] != "success":
                    floors_to_retry.append(f_name)
            
            # --- RETRY PASS ---
            if floors_to_retry:
                print(f"\n\n{'='*60}")
                print(f" RETRYING {len(floors_to_retry)} FAILED FLOORS ")
                print(f"{'='*60}")
                
                total_retries = len(floors_to_retry)
                for i, floor_name in enumerate(floors_to_retry, 1):
                    # Rerun the processing logic
                    retry_stats = process_floor(page, floor_name, output_dir, current_idx=i, total_floors=total_retries)
                    
                    # Replace the old stats in our execution summary with the new results
                    for idx, old_stats in enumerate(execution_summary):
                        if old_stats["floor_name"] == floor_name:
                            execution_summary[idx] = retry_stats
                            break
            
            # --- GENERATE EXCEL EXPORT SUMMARY ---
            if args.generate_extraction_results.lower() == 'true':
                export_data = []
                for stats in execution_summary:
                    export_data.append({
                        "floor_name": stats["floor_name"],
                        "successful_svg_pull": "YES" if stats["status"] == "success" else "NO",
                        "error_reason": stats["error_msg"] if stats["status"] != "success" else ""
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