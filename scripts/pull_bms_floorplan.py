import argparse
import getpass
import shutil
from playwright.sync_api import sync_playwright
import os
import re
import html
from urllib.parse import urlparse

BMS_URL_SUBSTRING = "webctrl"

# List of servers you have access to. The script will skip any server not in this list.
ALLOWED_SERVERS = [
    "https://webctrl-p-sif-app.corp.goog/",
    "https://webctrl-p-sfo1-app.corp.goog/",
    "https://webctrl-p-palm-app.corp.goog/",
    "https://webctrl-p-saga-app.corp.goog/",
    "https://webctrl-p-elli-app.corp.goog/",
    "https://webctrl-p-borr-app.corp.goog/",
    "https://webctrl-p-tyr-app.corp.goog/",
    "https://webctrl-p-joro-app.corp.goog/",
    "https://webctrl-p-magni-app.corp.goog/",
    "https://webctrl-p-nott-app.corp.goog/",
    "https://webctrl-p-zisa-app.corp.goog/",
    "https://webctrl-p-eostr-app.corp.goog/",
    "https://webctrl-p-frigg-app.corp.goog/",
    "https://webctrl-p-baldr-app.corp.goog/"
]

# Keywords used to identify if an 'area.gif' node is actually a floor
FLOOR_KEYWORDS = ["floor", "roof", "basement", "pad", "level", "mezzanine", "penthouse"]


def is_floor_node(node_name):
    """Returns True if the node's text implies it is a floor rather than a building."""
    name_lower = node_name.lower()
    return any(kw in name_lower for kw in FLOOR_KEYWORDS)


def get_base_url(url):
    """Extracts the base URL (scheme + netloc) to track visited servers."""
    if not url:
        return ""
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}".lower()


def load_manual_mappings(mappings_path):
    """
    Loads building-specific SVG filename mappings from manual_mappings.xlsx.
    Each non-'Sheet1' tab is treated as a building prefix (e.g., 'US-MTV-CE')
    with 'original_name' and 'save_name' columns.

    Returns:
        dict[str, dict[str, str]]: {building_prefix: {original_name: save_name}}
    """
    mappings = {}

    if not os.path.exists(mappings_path):
        print(f"Warning: Manual mappings file not found at '{mappings_path}'. Proceeding without manual mappings.")
        return mappings

    try:
        import openpyxl
    except ImportError:
        print("Warning: 'openpyxl' is not installed. Cannot load manual_mappings.xlsx; proceeding without manual mappings.")
        return mappings

    wb = None
    try:
        wb = openpyxl.load_workbook(mappings_path, read_only=True, data_only=True)
        for sheet_name in wb.sheetnames:
            clean_sheet_name = sheet_name.strip()
            if clean_sheet_name.lower() == "sheet1":
                continue

            ws = wb[sheet_name]
            rows = ws.iter_rows(values_only=True)
            header = next(rows, None)
            if not header:
                continue

            header_map = {
                str(col).strip().lower(): idx
                for idx, col in enumerate(header)
                if col is not None
            }
            orig_idx = header_map.get("original_name", 0)
            save_idx = header_map.get("save_name", 1)

            sheet_mappings = {}
            for row in rows:
                if not row or max(orig_idx, save_idx) >= len(row):
                    continue
                orig_val = row[orig_idx]
                save_val = row[save_idx]
                if orig_val is None or save_val is None:
                    continue

                orig_name = str(orig_val).strip()
                save_name = str(save_val).strip()
                if not orig_name or not save_name:
                    continue

                sheet_mappings[orig_name] = save_name

            if sheet_mappings:
                mappings[clean_sheet_name] = sheet_mappings

        total_rules = sum(len(v) for v in mappings.values())
        print(f"Loaded {total_rules} manual mapping(s) across {len(mappings)} building tab(s) from '{mappings_path}'.")
    except Exception as e:
        print(f"Warning: Failed to read manual mappings from '{mappings_path}': {e}")
    finally:
        if wb is not None:
            try:
                wb.close()
            except Exception:
                pass

    return mappings


def resolve_mapped_filename(safe_building, final_full_name, manual_mappings):
    """
    If safe_building (or the filename prefix) matches a non-Sheet1 tab in
    manual_mappings, returns the mapped save_name for the SVG. Otherwise
    returns the original '{final_full_name}.svg'.
    """
    original_filename = f"{final_full_name}.svg"
    if not manual_mappings:
        return original_filename, False

    matched_sheet = manual_mappings.get(safe_building)
    if matched_sheet is None:
        for prefix, sheet_map in manual_mappings.items():
            if original_filename.startswith(f"{prefix}-"):
                matched_sheet = sheet_map
                break

    if matched_sheet is None:
        return original_filename, False

    mapped_name = matched_sheet.get(original_filename) or matched_sheet.get(final_full_name)
    if not mapped_name:
        return original_filename, False

    if not mapped_name.lower().endswith(".svg"):
        mapped_name = f"{mapped_name}.svg"

    return mapped_name, True


def attach_to_bms_page(playwright):
    """Attach to the existing BMS tab in Chrome via CDP."""
    browser = None
    context = None
    page = None

    try:
        browser = playwright.chromium.connect_over_cdp("http://localhost:9222")
    except Exception as e:
        print(f"Failed to connect to Chrome via CDP: {str(e)}")
        return None, None, None

    try:
        if not browser.contexts:
            return None, None, None
        context = browser.contexts[0]
    except Exception as e:
        return None, None, None

    try:
        pages = context.pages or []
        page = next((p for p in pages if BMS_URL_SUBSTRING in (p.url or "").lower()), None)
    except Exception as e:
        return None, None, None

    if page is None:
        return None, None, None

    return browser, context, page


def generate_svg_for_floor(action_frame, path_list, output_dir, stats, svg_generated_floors, manual_mappings=None):
    """Handles the core logic of evaluating the DOM, building the SVG, and saving."""
    frame_body = action_frame.locator("body")
    
    extracted_data = frame_body.evaluate('''() => {
        let data = { width: 1000, height: 1000, equipment: [], compass: null };
        let minX = 999999, minY = 999999, maxX = -999999, maxY = -999999;
        
        let areas = document.querySelectorAll('map area');
        if (areas.length === 0) return null;
        
        let mapImg = document.querySelector('img[usemap]');
        if (mapImg) {
            let w = parseFloat(mapImg.style.width) || mapImg.width;
            let h = parseFloat(mapImg.style.height) || mapImg.height;
            if (w) data.width = w;
            if (h) data.height = h;
        }
        
        let compass = null;
        let imgs = document.querySelectorAll('img');
        imgs.forEach(img => {
            let src = img.getAttribute('src') || '';
            if (src.match(/North[%20]*Arrows/i)) {
                let filename = src.split('/').pop().toLowerCase();
                let match = filename.match(/^([a-z]+)/);
                let direction = match ? match[1] : 'north';
                
                let rotation = 0;
                switch(direction) {
                    case 'north': rotation = 0; break;
                    case 'northeast': rotation = 45; break;
                    case 'east': rotation = 90; break;
                    case 'southeast': rotation = 135; break;
                    case 'south': rotation = 180; break;
                    case 'southwest': rotation = 225; break;
                    case 'west': rotation = 270; break;
                    case 'northwest': rotation = 315; break;
                    default: rotation = 0;
                }
                
                let parent = img.closest('div');
                let x = 0, y = 0, w = 47, h = 47;
                
                if (parent) {
                    x = parseFloat(parent.style.left) || 0;
                    y = parseFloat(parent.style.top) || 0;
                    w = parseFloat(parent.style.width) || parseFloat(img.style.width) || 47;
                    h = parseFloat(parent.style.height) || parseFloat(img.style.height) || 47;
                }
                
                compass = { direction: direction, rotation: rotation, x: x, y: y, width: w, height: h };
            }
        });

        let nameMap = {};
        let anchors = document.querySelectorAll('a');
        anchors.forEach(a => {
            let href = a.getAttribute('href') || a.getAttribute('data-href') || '';
            let match = href.match(/'#([^']+)'/);
            if (match) {
                let id = match[1];
                let text = a.innerText.trim().replace(/\\n/g, ' ').replace(/\\s+/g, ' ');
                if (text) nameMap[id] = text;
            }
        });
        
        areas.forEach(area => {
            let shape = (area.getAttribute('shape') || 'rect').toLowerCase();
            if (shape === 'poly') shape = 'polygon';
            if (shape !== 'polygon' && shape !== 'rect') return;

            let href = area.getAttribute('href') || area.getAttribute('data-href') || '';
            let match = href.match(/'#([^']+)'/);
            let equipId = match ? match[1] : 'Unknown';
            
            let altText = area.getAttribute('alt') || '';
            let name = nameMap[equipId] || area.getAttribute('title') || altText || equipId;
            let coords = area.getAttribute('coords');
            
            if (coords) {
                let ptsArray = coords.split(',').map(s => parseFloat(s.trim())).filter(n => !isNaN(n));
                let points = [];
                let cx = 0, cy = 0, count = 0;
                
                if (shape === 'rect' && ptsArray.length >= 4) {
                    let x1 = ptsArray[0], y1 = ptsArray[1], x2 = ptsArray[2], y2 = ptsArray[3];
                    points = [x1+','+y1, x2+','+y1, x2+','+y2, x1+','+y2];
                    cx = (x1 + x2) / 2;
                    cy = (y1 + y2) / 2;
                    count = 4;
                    
                    if (x1 < minX) minX = x1;
                    if (x2 > maxX) maxX = x2;
                    if (y1 < minY) minY = y1;
                    if (y2 > maxY) maxY = y2;
                    if (x2 < minX) minX = x2;
                    if (x1 > maxX) maxX = x1;
                    if (y2 < minY) minY = y2;
                    if (y1 > maxY) maxY = y1;
                } else if (shape === 'polygon' && ptsArray.length >= 6) {
                    let sumX = 0, sumY = 0;
                    for (let i = 0; i < ptsArray.length - 1; i += 2) {
                        let px = ptsArray[i];
                        let py = ptsArray[i+1];
                        points.push(px + ',' + py);
                        sumX += px; sumY += py; count++;
                        
                        if (px < minX) minX = px;
                        if (px > maxX) maxX = px;
                        if (py < minY) minY = py;
                        if (py > maxY) maxY = py;
                    }
                    cx = sumX / count;
                    cy = sumY / count;
                }
                
                // Only save shapes that form valid areas (at least a triangle or rect)
                if (count >= 3) {
                    data.equipment.push({
                        id: equipId,
                        alt_text: altText.replace(/\\n/g, ' ').trim(),
                        name: name.replace(/\\n/g, ' '),
                        points: points.join(' '),
                        cx: cx,
                        cy: cy
                    });
                }
            }
        });
        
        if (compass) {
            if (compass.x < minX) minX = compass.x;
            if (compass.x + compass.width > maxX) maxX = compass.x + compass.width;
            if (compass.y < minY) minY = compass.y;
            if (compass.y + compass.height > maxY) maxY = compass.y + compass.height;
            data.compass = compass;
        }
        
        data.minX = minX === 999999 ? 0 : minX;
        data.minY = minY === 999999 ? 0 : minY;
        data.maxX = maxX === -999999 ? data.width : maxX;
        data.maxY = maxY === -999999 ? data.height : maxY;
        
        return data;
    }''')

    if not extracted_data or len(extracted_data.get('equipment', [])) == 0:
        print(" -> No interactive map polygons found for this floor. Skipping save.")
        stats["empty_or_no_polygons"] += 1
    else:
        min_x, min_y = extracted_data['minX'], extracted_data['minY']
        max_x, max_y = extracted_data['maxX'], extracted_data['maxY']
        
        pad_x = 20 if (max_x - min_x) * 0.05 == 0 else (max_x - min_x) * 0.05
        pad_y = 20 if (max_y - min_y) * 0.05 == 0 else (max_y - min_y) * 0.05
        
        vb_x = min_x - pad_x
        vb_y = min_y - pad_y
        vb_w = (max_x - min_x) + (pad_x * 2)
        vb_h = (max_y - min_y) + (pad_y * 2)

        svg_content = f'''<?xml version="1.0" encoding="UTF-8"?>
<svg viewBox="{vb_x:.2f} {vb_y:.2f} {vb_w:.2f} {vb_h:.2f}" xmlns="http://www.w3.org/2000/svg" style="width:100%; height:100%; background: #ffffff;">
<style>
    .bms-room polygon {{
        fill: rgba(26, 115, 232, 0.15); 
        stroke: #1a73e8; stroke-width: 1px;
        transition: fill 0.2s, stroke-width 0.2s; cursor: pointer;
    }}
    .bms-room:hover polygon {{
        fill: rgba(26, 115, 232, 0.4); 
        stroke-width: 3px; 
    }}
    .bms-room text {{
        font-size: 12px; font-family: sans-serif; font-weight: bold; fill: #333;
        pointer-events: none; text-anchor: middle; dominant-baseline: middle;
    }}
</style>
'''
        for eq in extracted_data['equipment']:
            safe_equip_name = html.escape(eq["name"])
            svg_content += f'    <g class="bms-room" id="{eq["id"]}" data-name="{safe_equip_name}">\n'
            svg_content += f'        <polygon points="{eq["points"]}" />\n'
            svg_content += f'        <text x="{eq["cx"]}" y="{eq["cy"]}">{safe_equip_name}</text>\n'
            svg_content += f'    </g>\n'
        
        compass_data = extracted_data.get('compass')
        if compass_data:
            rotation = compass_data.get('rotation', 0)
            c_x = compass_data['x'] + (compass_data['width'] / 2)
            c_y = compass_data['y'] + (compass_data['height'] / 2)
            compass_scale = compass_data['width'] / 80.0
            
            svg_content += f'''    <!-- Compass Indicator -->
<g class="bms-compass" transform="translate({c_x}, {c_y}) scale({compass_scale})">
    <circle cx="0" cy="0" r="40" fill="#ffffff" stroke="#6c757d" stroke-width="2"/>
    <g transform="rotate({rotation})">
        <polygon points="-8,0 0,-25 8,0" fill="#d32f2f"/>
        <polygon points="-8,0 0,25 8,0" fill="#9e9e9e"/>
        <circle cx="0" cy="0" r="3" fill="#333333"/>
        <text x="0" y="-33" font-size="14" font-family="sans-serif" font-weight="bold" fill="#343a40" text-anchor="middle" dominant-baseline="middle" transform="rotate({-rotation}, 0, -33)">N</text>
    </g>
</g>
'''
        
        svg_content += '</svg>'

        # --- FILENAME EXTRACTION LOGIC ---
        floor_name_raw = path_list[-1] if path_list else "UnknownFloor"
        
        building_code = "UnknownBuilding"
        for parent_text in reversed(path_list[:-1]):
            match = re.search(r'%([^%]+)%', parent_text)
            if match:
                building_code = match.group(1)
                break
        else:
            if len(path_list) > 1:
                building_code = path_list[-2]

        safe_building = re.sub(r'[^a-zA-Z0-9\-]', '_', building_code)
        safe_building = re.sub(r'_+', '_', safe_building).strip('_')
        
        clean_raw_floor = re.sub(r'[^a-zA-Z0-9\-]', '_', floor_name_raw)
        clean_raw_floor = re.sub(r'_+', '_', clean_raw_floor).strip('_')
        
        final_full_name = f"{safe_building}-{clean_raw_floor}"
        
        # Prevent SVG generation if the floor is evaluated as a roof
        if 'roof' in clean_raw_floor.lower() or clean_raw_floor == 'R':
            print(f" -> Identified as a roof. Skipping SVG generation for: {final_full_name}")
            stats["roofs_skipped"] += 1
        else:
            save_filename, was_remapped = resolve_mapped_filename(
                safe_building=safe_building,
                final_full_name=final_full_name,
                manual_mappings=manual_mappings,
            )
            if was_remapped:
                print(f" -> Applying manual mapping: {final_full_name}.svg -> {save_filename}")
                stats["manually_remapped"] = stats.get("manually_remapped", 0) + 1

            file_path = os.path.join(output_dir, save_filename)
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(svg_content)
                    
            print(f" -> Pure Vector SVG Map saved: {file_path}")
            stats["successful_extractions"] += 1
            
            # Store the EXACT file name outputted to disk into the final set
            svg_generated_floors.add(os.path.basename(file_path))


def process_single_server(page, output_dir, server_prefix, stats, svg_generated_floors, manual_mappings=None):
    """Encapsulates the floor traversal and SVG generation for a single BMS server."""
    try:
        page.wait_for_selector("#navTableFrame", timeout=15000)
    except Exception:
        print(" -> Warning: #navTableFrame not ready, might cause issues.")
        
    nav_table_frame = page.frame_locator("#navTableFrame")
    nav_content = nav_table_frame.frame_locator("#navContent")
    action_frame = page.frame_locator("#actionContent")

    processed_floors = set()
    expansion_attempts = {}

    while True:
        try:
            current_areas = nav_content.locator("body").evaluate('''() => {
                let results = [];
                document.querySelectorAll('.TreeCtrl-outer').forEach(n => {
                    let firstDiv = n.querySelector(':scope > div:first-child');
                    if (!firstDiv) return;
                    
                    let icon = firstDiv.querySelector('img.TreeCtrl-icon');
                    
                    if (icon && icon.src.includes('type/area.gif')) {
                        let textNode = firstDiv.querySelector('nobr.TreeCtrl-text');
                        let text = textNode ? textNode.innerText.trim() : "";
                        
                        let twisty = firstDiv.querySelector('img.TreeCtrl-twisty');
                        let isCollapsed = twisty && twisty.src.includes('clean_collapsed.png');
                        
                        let path = [];
                        let curr = n;
                        while (curr) {
                            if (curr.classList && curr.classList.contains('TreeCtrl-outer')) {
                                let currFirstDiv = curr.querySelector(':scope > div:first-child');
                                if (currFirstDiv) {
                                    let tn = currFirstDiv.querySelector('nobr.TreeCtrl-text');
                                    if (tn) path.unshift(tn.innerText.trim());
                                }
                            }
                            let parent = curr.parentElement;
                            curr = parent ? parent.closest('.TreeCtrl-outer') : null;
                        }
                        
                        results.push({ id: n.id, text: text, isCollapsed: isCollapsed, path: path });
                    }
                });
                return results;
            }''')
        except Exception as e:
            print(f" -> Error reading tree DOM: {e}")
            break

        target_to_expand = None
        target_to_scrape = None

        for node in current_areas:
            if is_floor_node(node['text']):
                if node['id'] not in processed_floors:
                    target_to_scrape = node
                    break
            else:
                if node['isCollapsed'] and expansion_attempts.get(node['id'], 0) < 3:
                    target_to_expand = node
                    break
        
        if target_to_scrape:
            target_id = target_to_scrape['id']
            path_str = " > ".join(target_to_scrape['path'])
            print(f"\nProcessing Floor: {path_str}")
            stats["total_floors_analyzed"] += 1

            try:
                clickable_node = nav_content.locator(f"#{target_id} > div:first-child span.TreeCtrl-content").first
                clickable_node.scroll_into_view_if_needed()
                clickable_node.click(force=True)
                
                processed_floors.add(target_id)
                
                print(" -> Extracting floor plan SVG...")
                page.wait_for_timeout(3500)
                
                generate_svg_for_floor(
                    action_frame=action_frame,
                    path_list=target_to_scrape['path'],
                    output_dir=output_dir,
                    stats=stats,
                    svg_generated_floors=svg_generated_floors,
                    manual_mappings=manual_mappings,
                )

            except Exception as e:
                print(f" -> Error during interaction/extraction for Area {path_str}: {str(e)}")
                stats["errors"] += 1

        elif target_to_expand:
            target_id = target_to_expand['id']
            path_str = " > ".join(target_to_expand['path'])
            
            expansion_attempts[target_id] = expansion_attempts.get(target_id, 0) + 1
            attempt = expansion_attempts[target_id]
            print(f"\nExpanding Container [{attempt}/3]: {path_str}")
            
            try:
                nav_content.locator("body").evaluate(f'''() => {{
                    let node = document.getElementById("{target_id}");
                    if (node) {{
                        let twisty = node.querySelector(':scope > div:first-child img.TreeCtrl-twisty');
                        if (twisty) twisty.click();
                    }}
                }}''')
                
                page.wait_for_timeout(2500)

            except Exception as e:
                print(f" -> Error expanding node: {str(e)}")
        
        else:
            break


def main():
    parser = argparse.ArgumentParser(description="BMS Floor Plan SVG Scraper")
    parser.add_argument("--single_floor_pull", type=str.lower, choices=['true', 'false'], default='false',
                        help="Set to 'true' to only extract the SVG from the currently open page without navigating.")
    args = parser.parse_args()
    
    single_floor_pull = args.single_floor_pull == 'true'

    # Only ask for credentials if we actually plan on switching servers
    if not single_floor_pull:
        print("Please enter your BMS credentials.")
        bms_username = input("Username: ").strip()
        bms_password = getpass.getpass("Password: ")
    else:
        bms_username, bms_password = None, None

    # Calculate absolute paths based on this script's location
    script_dir = os.path.dirname(os.path.abspath(__file__))
    output_dir = os.path.abspath(os.path.join(script_dir, "..", "bms_svgs"))
    mappings_path = os.path.abspath(os.path.join(script_dir, "..", "resource_files", "manual_mappings.xlsx"))

    manual_mappings = load_manual_mappings(mappings_path)
    
    # Wipe the directory clean on a full crawl to prevent mixing old and new data
    if not single_floor_pull and os.path.exists(output_dir):
        print(f"Clearing existing '{output_dir}' directory to prevent mixing old data...")
        shutil.rmtree(output_dir)
        
    os.makedirs(output_dir, exist_ok=True)
    
    global_stats = {
        "total_floors_analyzed": 0,
        "successful_extractions": 0,
        "manually_remapped": 0,
        "roofs_skipped": 0,
        "empty_or_no_polygons": 0,
        "errors": 0
    }
    
    svg_generated_floors = set()
    
    allowed_server_bases = {get_base_url(url) for url in ALLOWED_SERVERS}
    visited_servers = set()

    try:
        with sync_playwright() as p:
            browser, context, page = attach_to_bms_page(p)
            if not page:
                print("Could not attach to the BMS tab. Make sure Chrome is running with --remote-debugging-port=9222 and BMS is open.")
                return
            
            print(f"Successfully attached to BMS: {page.url}")
            
            if single_floor_pull:
                print("\nExecuting single floor pull on current page...")
                nav_table_frame = page.frame_locator("#navTableFrame")
                nav_content = nav_table_frame.frame_locator("#navContent")
                action_frame = page.frame_locator("#actionContent")
                
                # Attempt to extract the path by finding the selected node in the navigation tree
                try:
                    path_list = nav_content.locator("body").evaluate('''() => {
                        let path = [];
                        let selected = document.querySelector('.TreeCtrl-selected');
                        if (!selected) {
                            return ["UnknownBuilding", "SingleFloorPull"];
                        }
                        let curr = selected.closest('.TreeCtrl-outer');
                        while (curr) {
                            let firstDiv = curr.querySelector(':scope > div:first-child');
                            if (firstDiv) {
                                let tn = firstDiv.querySelector('nobr.TreeCtrl-text');
                                if (tn) path.unshift(tn.innerText.trim());
                            }
                            let parent = curr.parentElement;
                            curr = parent ? parent.closest('.TreeCtrl-outer') : null;
                        }
                        return path.length > 0 ? path : ["UnknownBuilding", "SingleFloorPull"];
                    }''')
                except Exception:
                    path_list = ["UnknownBuilding", "SingleFloorPull"]
                
                global_stats["total_floors_analyzed"] += 1
                print(" -> Extracting floor plan SVG...")
                generate_svg_for_floor(
                    action_frame=action_frame,
                    path_list=path_list,
                    output_dir=output_dir,
                    stats=global_stats,
                    svg_generated_floors=svg_generated_floors,
                    manual_mappings=manual_mappings,
                )
                print("\nSingle floor pull complete.")
                
            else:
                while True:
                    current_base_url = get_base_url(page.url)
                    visited_servers.add(current_base_url)
                    
                    server_prefix = ""
                    parsed = urlparse(page.url)
                    if parsed.netloc:
                        server_prefix = re.sub(r'[^a-zA-Z0-9]', '_', parsed.netloc.split('.')[0])
                    
                    print(f"\n{'='*60}")
                    print(f"Crawling Server: {current_base_url or 'Unknown'}")
                    print(f"{'='*60}")
                    
                    process_single_server(
                        page,
                        output_dir,
                        server_prefix,
                        global_stats,
                        svg_generated_floors,
                        manual_mappings=manual_mappings,
                    )
                    
                    print(f"\nFinished crawling server: {current_base_url}")
                    
                    print("Navigating to Server Selection page...")
                    nav_table_frame = page.frame_locator("#navTableFrame")
                    nav_content = nav_table_frame.frame_locator("#navContent")
                    
                    try:
                        system_icon = nav_content.locator('img.TreeCtrl-icon[src*="type/system.gif"]').first
                        system_icon.scroll_into_view_if_needed()
                        system_icon.click(force=True)
                    except Exception as e:
                        print(f"Failed to find or click the system icon to switch servers: {e}")
                        break
                        
                    page.wait_for_timeout(4000) 
                    
                    action_frame = page.frame_locator("#actionContent")
                    
                    try:
                        links_data = action_frame.locator('a[target="_blank"]').evaluate_all('''nodes => {
                            return nodes
                                .filter(n => n.href && n.href.startsWith("http"))
                                .map(n => ({ href: n.href, text: n.innerText.trim() }));
                        }''')
                    except Exception as e:
                        print(f"Failed to extract server links from action frame: {e}")
                        break
                    
                    next_server_href = None
                    next_server_text = None
                    
                    for link in links_data:
                        link_href = link['href']
                        link_base_url = get_base_url(link_href)
                        
                        if not link_base_url:
                            continue
                            
                        if link_base_url not in allowed_server_bases:
                            if link_base_url not in visited_servers:
                                print(f" -> Skipping unauthorized server: {link['text']} ({link_base_url})")
                                visited_servers.add(link_base_url)
                            continue
                        
                        if link_base_url not in visited_servers:
                            next_server_href = link_href
                            next_server_text = link['text']
                            break
                            
                    if not next_server_href:
                        print("\nAll authorized servers have been successfully visited! Multi-server crawl complete.")
                        break
                        
                    print(f"Switching to next unvisited server: {next_server_text} ({next_server_href})")
                    
                    try:
                        print("Closing previous server tab to conserve browser memory...")
                        try:
                            page.close()
                        except Exception:
                            pass
                        
                        print(f"Opening new tab directly to {next_server_href} ...")
                        new_page = context.new_page()
                        new_page.goto(next_server_href, wait_until="domcontentloaded")
                        
                        page = new_page
                        print("Successfully attached to new tab context.")
                        
                        try:
                            login_btn = page.wait_for_selector("input#submit[value='Log in']", timeout=4000)
                            if login_btn:
                                print("Login screen detected. Entering credentials...")
                                page.locator("input#nameInput").fill(bms_username)
                                page.locator("input#pass").fill(bms_password)
                                
                                print("Clicking 'Log in'...")
                                login_btn.click()
                                page.wait_for_load_state("domcontentloaded")
                                page.wait_for_timeout(2000)
                        except Exception:
                            print("No login screen detected (or already authenticated). Proceeding...")
                        
                        page.wait_for_timeout(5000) 
                        
                    except Exception as e:
                        print(f"Failed to navigate to the next server tab: {e}")
                        break

                print("\nFinished generating all BMS Vector Maps globally.")

    except Exception as e:
        print(f"Fatal Error: {str(e)}")
        
    finally:
        actual_crawled_servers = [s for s in visited_servers if s in allowed_server_bases]
        
        print(f"\n{'='*60}")
        print("                 FINAL CRAWL SUMMARY                 ")
        print(f"{'='*60}")
        if not single_floor_pull:
            print(f"Authorized Servers Crawled: {len(actual_crawled_servers)} / {len(allowed_server_bases)}")
        print(f"Total Floors Analyzed:      {global_stats['total_floors_analyzed']}")
        print(f"Successful SVG Extractions: {global_stats['successful_extractions']}")
        print(f"Manually Remapped SVGs:     {global_stats['manually_remapped']}")
        print(f"Roofs Skipped (No SVG):     {global_stats['roofs_skipped']}")
        print(f"Floors w/ No Polygons:      {global_stats['empty_or_no_polygons']}")
        print(f"Errors Encountered:         {global_stats['errors']}")
        print(f"{'='*60}\n")

        # --- Exporting Unique Floor List ---
        # Only export the floor list if this is a full crawl, preventing overwrites of the master list
        if svg_generated_floors and not single_floor_pull:
            print("Generating unique floor list export...")
            excel_floor_list_path = os.path.join(output_dir, "floor_list.xlsx")
            csv_floor_list_path = os.path.join(output_dir, "floor_list.csv")
            
            unique_floors = list(svg_generated_floors)
            unique_floors.sort()
            
            try:
                import pandas as pd
                df_floors = pd.DataFrame(unique_floors, columns=["floor_name"])
                df_floors.to_excel(excel_floor_list_path, index=False)
                print(f" -> Successfully saved floor list to {excel_floor_list_path}")
            except ImportError:
                print(" -> Warning: 'pandas' or 'openpyxl' not installed. Falling back to CSV export...")
                import csv
                try:
                    with open(csv_floor_list_path, "w", newline="", encoding="utf-8") as f:
                        writer = csv.writer(f)
                        writer.writerow(["floor_name"])
                        for f_name in unique_floors:
                            writer.writerow([f_name])
                    print(f" -> Successfully saved floor list to {csv_floor_list_path}")
                except Exception as e:
                    print(f" -> Failed to save CSV file: {e}")
            except Exception as e:
                print(f" -> Failed to save Excel file: {e}")


if __name__ == "__main__":
    main()