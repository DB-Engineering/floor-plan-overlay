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


def generate_svg_for_floor(action_frame, path_list, output_dir, stats, conversions_list, building_floor_tracker, svg_generated_floors):
    """Handles the core logic of evaluating the DOM, building the SVG, resolving naming collisions, and saving."""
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
        
        safe_floor = clean_raw_floor

        # Checking top-down from 10 to 1 so 'level_10' isn't intercepted by 'level_1'
        floor_patterns = [
            (r'tenth_floor|10th_floor|level_10', '10'),
            (r'ninth_floor|9th_floor|level_9', '9'),
            (r'eighth_floor|8th_floor|level_8', '8'),
            (r'seventh_floor|7th_floor|level_7', '7'),
            (r'sixth_floor|6th_floor|level_6', '6'),
            (r'fifth_floor|5th_floor|level_5', '5'),
            (r'fourth_floor|4th_floor|level_4', '4'),
            (r'third_floor|3rd_floor|level_3', '3'),
            (r'second_floor|2nd_floor|level_2', '2'),
            (r'first_floor|1st_floor|level_1', '1'),
            (r'roof', 'R'),
            (r'mezzanine', 'M'),
            (r'basement', 'B')
        ]
        
        safe_floor_lower = safe_floor.lower()
        for pattern, num_str in floor_patterns:
            if re.search(pattern, safe_floor_lower):
                safe_floor = num_str
                break
                
        # Collision Detection & Resolution Logic
        proposed_full = f"{safe_building}-{safe_floor}"
        
        if proposed_full in building_floor_tracker:
            prev_entry = building_floor_tracker[proposed_full]
            
            # Only trigger a collision if the actual original raw floor names are different
            if prev_entry["original_raw"] != floor_name_raw:
                if not prev_entry["collided"]:
                    # Revert the previous file
                    prev_entry["collided"] = True
                    old_filepath = prev_entry["filepath"]
                    new_prev_clean = prev_entry["clean_raw"]
                    new_prev_filepath = os.path.join(output_dir, f"{safe_building}-{new_prev_clean}.svg")
                    
                    if os.path.exists(old_filepath):
                        os.rename(old_filepath, new_prev_filepath)
                        print(f" -> Collision detected for {proposed_full}! Renamed existing file to avoid overwrite.")
                        prev_entry["filepath"] = new_prev_filepath
                        
                    # Update previous entry in the conversions_list spreadsheet
                    for conv in conversions_list:
                        if conv["bms_building_name"] == prev_entry["building_code"] and conv["bms_original_floor_name"] == prev_entry["original_raw"]:
                            conv["bms_full_floor_name"] = f"{safe_building}-{prev_entry['original_raw']}"
                            
                            # If the previous file was a valid SVG (not a roof), update it in the SVG tracking list
                            proposed_filename = f"{safe_building}-{safe_floor}.svg"
                            old_filename = f"{safe_building}-{prev_entry['clean_raw']}.svg"
                            if proposed_filename in svg_generated_floors:
                                svg_generated_floors.remove(proposed_filename)
                                svg_generated_floors.add(old_filename)
                            break
                            
                # Current item inherits collision reverted names
                final_file_floor = clean_raw_floor
                final_full_name = f"{safe_building}-{floor_name_raw}"
            else:
                # Edge case: Same floor scraped again. Overwrite normally.
                final_file_floor = safe_floor
                final_full_name = proposed_full
        else:
            # No collision detected
            final_file_floor = safe_floor
            final_full_name = proposed_full
            
            file_path = os.path.join(output_dir, f"{safe_building}-{final_file_floor}.svg")
            building_floor_tracker[proposed_full] = {
                "building_code": building_code,
                "original_raw": floor_name_raw,
                "clean_raw": clean_raw_floor,
                "filepath": file_path,
                "collided": False
            }
        
        file_path = os.path.join(output_dir, f"{safe_building}-{final_file_floor}.svg")
        
        # Log building name, original raw floor name, converted int, and final full name
        conversions_list.append({
            "bms_building_name": building_code,
            "bms_original_floor_name": floor_name_raw,
            "bms_converted_floor_name": safe_floor,
            "bms_full_floor_name": final_full_name
        })
        
        # Prevent SVG generation if the floor is evaluated as a roof
        if safe_floor == 'R':
            print(f" -> Identified as a roof ('R'). Skipping SVG generation for: {final_full_name}")
            stats["roofs_skipped"] += 1
        else:
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(svg_content)
                    
            print(f" -> Pure Vector SVG Map saved: {file_path}")
            stats["successful_extractions"] += 1
            
            # Store the EXACT file name outputted to disk into the final set
            svg_generated_floors.add(os.path.basename(file_path))


def process_single_server(page, output_dir, server_prefix, stats, conversions_list, building_floor_tracker, svg_generated_floors):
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
                    conversions_list=conversions_list,
                    building_floor_tracker=building_floor_tracker,
                    svg_generated_floors=svg_generated_floors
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
    parser.add_argument("--create_floor_name_conversions", type=str.lower, choices=['true', 'false'], default='false',
                        help="Set to 'true' to extract and save bms_name_conversions.xlsx")
    parser.add_argument("--single_floor_pull", type=str.lower, choices=['true', 'false'], default='false',
                        help="Set to 'true' to only extract the SVG from the currently open page without navigating.")
    args = parser.parse_args()
    
    create_conversions = args.create_floor_name_conversions == 'true'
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
    
    # Wipe the directory clean on a full crawl to prevent mixing old and new data
    if not single_floor_pull and os.path.exists(output_dir):
        print(f"Clearing existing '{output_dir}' directory to prevent mixing old data...")
        shutil.rmtree(output_dir)
        
    os.makedirs(output_dir, exist_ok=True)
    
    global_stats = {
        "total_floors_analyzed": 0,
        "successful_extractions": 0,
        "roofs_skipped": 0,
        "empty_or_no_polygons": 0,
        "errors": 0
    }
    
    conversions_list = []
    building_floor_tracker = {}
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
                    conversions_list=conversions_list,
                    building_floor_tracker=building_floor_tracker,
                    svg_generated_floors=svg_generated_floors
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
                    
                    process_single_server(page, output_dir, server_prefix, global_stats, conversions_list, building_floor_tracker, svg_generated_floors)
                    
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
        print(f"Roofs Skipped (No SVG):     {global_stats['roofs_skipped']}")
        print(f"Floors w/ No Polygons:      {global_stats['empty_or_no_polygons']}")
        print(f"Errors Encountered:         {global_stats['errors']}")
        print(f"{'='*60}\n")
        
        # --- Exporting Name Conversions ---
        if create_conversions and conversions_list:
            print("Generating conversions export...")
            excel_path = os.path.join(output_dir, "bms_name_conversions.xlsx")
            csv_path = os.path.join(output_dir, "bms_name_conversions.csv")
            try:
                import pandas as pd
                df = pd.DataFrame(conversions_list).drop_duplicates()
                df = df[["bms_building_name", "bms_original_floor_name", "bms_converted_floor_name", "bms_full_floor_name"]]
                df.to_excel(excel_path, index=False)
                print(f" -> Successfully saved conversions to {excel_path}")
            except ImportError:
                print(" -> Warning: 'pandas' or 'openpyxl' not installed. Falling back to CSV export...")
                import csv
                try:
                    with open(csv_path, "w", newline="", encoding="utf-8") as f:
                        writer = csv.DictWriter(f, fieldnames=["bms_building_name", "bms_original_floor_name", "bms_converted_floor_name", "bms_full_floor_name"])
                        writer.writeheader()
                        seen = set()
                        for row in conversions_list:
                            t = (row["bms_building_name"], row["bms_original_floor_name"], row["bms_converted_floor_name"], row["bms_full_floor_name"])
                            if t not in seen:
                                writer.writerow(row)
                                seen.add(t)
                    print(f" -> Successfully saved conversions to {csv_path}")
                except Exception as e:
                    print(f" -> Failed to save CSV file: {e}")
            except Exception as e:
                print(f" -> Failed to save Excel file: {e}")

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