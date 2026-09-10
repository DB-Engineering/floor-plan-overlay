import os
import re
import json
import html
import math
import argparse
import shutil
from shapely.geometry import Polygon, Point
from shapely.affinity import translate, rotate, scale
from shapely.ops import unary_union

try:
    import openpyxl
except ImportError:
    print("❌ Critical Error: The 'openpyxl' library is required to export to XLSX.")
    print("Please install it by running: pip install openpyxl")
    exit(1)

def make_valid_polygon(pts):
    # Buffer(0) automatically heals bowties and self-intersecting polygons natively
    poly = Polygon(pts)
    return poly.buffer(0)

def extract_fs_rooms(svg_content):
    rooms = {}
    for g_match in re.finditer(r'<g\s+([^>]*floor-plan-space[^>]*)>', svg_content):
        g_attrs = g_match.group(1)
        id_match = re.search(r'id="([^"]+)"', g_attrs)
        if not id_match: continue
            
        room_id = id_match.group(1)
        if 'Temporary Desk' in g_attrs or 'TEMP' in room_id:
            continue
            
        g_end = svg_content.find('</g>', g_match.end())
        if g_end == -1: continue
        
        inner_svg = svg_content[g_match.end():g_end]
        polys = []
        
        # 1. Extract Polygons
        for poly_match in re.finditer(r'<polygon[^>]*points="([^"]+)"', inner_svg):
            points_str = poly_match.group(1).replace(',', ' ')
            coords = [float(x) for x in points_str.split()]
            if len(coords) >= 6:
                pts = [(coords[i], coords[i+1]) for i in range(0, len(coords)-1, 2)]
                polys.append(make_valid_polygon(pts))
                
        # 2. Extract Rectangles
        for rect_match in re.finditer(r'<rect([^>]+)>', inner_svg):
            attrs = rect_match.group(1)
            x_m = re.search(r'\bx="([^"]+)"', attrs)
            y_m = re.search(r'\by="([^"]+)"', attrs)
            w_m = re.search(r'\bwidth="([^"]+)"', attrs)
            h_m = re.search(r'\bheight="([^"]+)"', attrs)
            if w_m and h_m:
                x = float(x_m.group(1)) if x_m else 0.0
                y = float(y_m.group(1)) if y_m else 0.0
                w = float(w_m.group(1))
                h = float(h_m.group(1))
                if w > 0 and h > 0:
                    pts = [(x, y), (x+w, y), (x+w, y+h), (x, y+h)]
                    polys.append(make_valid_polygon(pts))

        # 3. Extract Paths
        for path_match in re.finditer(r'<path[^>]*d="([^"]+)"', inner_svg):
            d = path_match.group(1)
            coords = [float(x) for x in re.findall(r'[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?', d)]
            if len(coords) >= 6:
                pts = [(coords[i], coords[i+1]) for i in range(0, len(coords)-1, 2)]
                polys.append(make_valid_polygon(pts))

        if not polys: continue
        combined_poly = unary_union(polys).buffer(0)
        
        cls_match = re.search(r'space-class="([^"]*)"', inner_svg)
        ppl_match = re.search(r'space-person-names="([^"]*)"', inner_svg)
        title_match = re.search(r'<title>(.*?)</title>', inner_svg, re.DOTALL)
        
        data = {
            "Layer": "Floor Scope",
            "Room ID": room_id,
            "Space Class": cls_match.group(1) if cls_match else "N/A",
            "Assigned": ppl_match.group(1) if ppl_match and ppl_match.group(1) else "None",
            "Title": title_match.group(1).replace('\n', ' | ') if title_match else ""
        }
        
        # Group duplicates into MultiPolygons instead of overwriting
        if room_id in rooms:
            existing_poly = rooms[room_id]['poly']
            merged = unary_union([existing_poly, combined_poly]).buffer(0)
            rooms[room_id]['poly'] = merged
        else:
            rooms[room_id] = {'poly': combined_poly, 'data': data}
            
    return rooms

def extract_bms_rooms(svg_content):
    rooms = {}
    for g_match in re.finditer(r'<g\s+([^>]*class="[^"]*bms-room[^"]*"[^>]*)>', svg_content):
        g_attrs = g_match.group(1)
        id_match = re.search(r'id="([^"]+)"', g_attrs)
        if not id_match: continue
            
        room_id = id_match.group(1)
        g_end = svg_content.find('</g>', g_match.end())
        if g_end == -1: continue
        
        inner_svg = svg_content[g_match.end():g_end]
        polys = []
        
        # 1. Extract Polygons
        for poly_match in re.finditer(r'<polygon[^>]*points="([^"]+)"', inner_svg):
            points_str = poly_match.group(1).replace(',', ' ')
            coords = [float(x) for x in points_str.split()]
            if len(coords) >= 6:
                pts = [(coords[i], coords[i+1]) for i in range(0, len(coords)-1, 2)]
                polys.append(make_valid_polygon(pts))
                
        # 2. Extract Rectangles
        for rect_match in re.finditer(r'<rect([^>]+)>', inner_svg):
            attrs = rect_match.group(1)
            x_m = re.search(r'\bx="([^"]+)"', attrs)
            y_m = re.search(r'\by="([^"]+)"', attrs)
            w_m = re.search(r'\bwidth="([^"]+)"', attrs)
            h_m = re.search(r'\bheight="([^"]+)"', attrs)
            if w_m and h_m:
                x = float(x_m.group(1)) if x_m else 0.0
                y = float(y_m.group(1)) if y_m else 0.0
                w = float(w_m.group(1))
                h = float(h_m.group(1))
                if w > 0 and h > 0:
                    pts = [(x, y), (x+w, y), (x+w, y+h), (x, y+h)]
                    polys.append(make_valid_polygon(pts))

        # 3. Extract Paths
        for path_match in re.finditer(r'<path[^>]*d="([^"]+)"', inner_svg):
            d = path_match.group(1)
            coords = [float(x) for x in re.findall(r'[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?', d)]
            if len(coords) >= 6:
                pts = [(coords[i], coords[i+1]) for i in range(0, len(coords)-1, 2)]
                polys.append(make_valid_polygon(pts))

        if not polys: continue
        combined_poly = unary_union(polys).buffer(0)

        if combined_poly.area > 5:
            name_match = re.search(r'data-name="([^"]*)"', g_attrs)
            txt_match = re.search(r'<text[^>]*>(.*?)</text>', inner_svg, re.DOTALL)
            
            data = {
                "Layer": "BMS HVAC",
                "Zone ID": room_id,
                "Data Name": name_match.group(1) if name_match else "N/A",
                "Text Label": txt_match.group(1).strip() if txt_match else "N/A"
            }
            
            # Group duplicates into MultiPolygons instead of overwriting
            if room_id in rooms:
                existing_poly = rooms[room_id]['poly']
                merged = unary_union([existing_poly, combined_poly]).buffer(0)
                rooms[room_id]['poly'] = merged
            else:
                rooms[room_id] = {'poly': combined_poly, 'data': data}
                
    return rooms

def load_manual_alignments(file_path):
    if not file_path or not os.path.exists(file_path):
        return {}
        
    alignments = {}
    try:
        wb = openpyxl.load_workbook(file_path)
        ws = wb.active
        headers = [str(cell.value).strip().lower() for cell in ws[1]]
        
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row[0]: continue
            data = dict(zip(headers, row))
            alignments[str(data.get('floor_name', ''))] = {
                'translate_x': float(data.get('translate_x', 0) or 0),
                'translate_y': float(data.get('translate_y', 0) or 0),
                'scale_aspect': float(data.get('scale_aspect', 1) or 1),
                'scale_x': float(data.get('scale_x', 1) or 1),
                'scale_y': float(data.get('scale_y', 1) or 1),
                'rotate': float(data.get('rotate', 0) or 0)
            }
        print(f"📥 Loaded {len(alignments)} manual alignments from {file_path}")
    except Exception as e:
        print(f"⚠️ Could not load manual alignments from {file_path}: {e}")
        
    return alignments

def load_manual_mappings(file_path):
    if not file_path or not os.path.exists(file_path):
        return {}
        
    mappings = {}
    try:
        wb = openpyxl.load_workbook(file_path)
        ws = wb.active
        headers = [str(cell.value).strip().lower() if cell.value else "" for cell in ws[1]]
        
        if 'floor_name' not in headers or 'execute_mapping' not in headers:
            print(f"⚠️ Warning: 'floor_name' or 'execute_mapping' missing in {file_path}")
            return mappings
            
        fn_idx = headers.index('floor_name')
        fs_idx = headers.index('floorscope_mapping') if 'floorscope_mapping' in headers else -1
        ex_idx = headers.index('execute_mapping')
        
        for row in ws.iter_rows(min_row=2, values_only=True):
            floor_name = str(row[fn_idx]).strip() if row[fn_idx] is not None else ""
            fs_map = str(row[fs_idx]).strip() if fs_idx != -1 and row[fs_idx] is not None else ""
            execute_flag = str(row[ex_idx]).strip().upper() if row[ex_idx] is not None else ""
            
            if floor_name:
                bms_ident = floor_name
                if bms_ident.lower().startswith('bms_'): bms_ident = bms_ident[4:]
                if bms_ident.lower().endswith('.svg'): bms_ident = bms_ident[:-4]
                
                if fs_map == '-':
                    fs_map = ""
                elif fs_map:
                    if fs_map.lower().startswith('floorscope_'): fs_map = fs_map[11:]
                    if fs_map.lower().endswith('.svg'): fs_map = fs_map[:-4]
                    
                mappings[bms_ident] = {
                    'fs_map': fs_map,
                    'execute': execute_flag
                }
                
        print(f"📥 Loaded {len(mappings)} manual file mappings from {file_path}")
    except Exception as e:
        print(f"⚠️ Could not load manual file mappings from {file_path}: {e}")
        
    return mappings

def get_bounds(rooms_dict):
    all_pts = []
    def extract_pts(geom):
        if geom.is_empty: return
        if geom.geom_type == 'Polygon':
            all_pts.extend(list(geom.exterior.coords))
        elif geom.geom_type == 'MultiPolygon':
            for p in geom.geoms:
                all_pts.extend(list(p.exterior.coords))

    if isinstance(rooms_dict, dict):
        for val in rooms_dict.values():
            if isinstance(val, dict) and 'poly' in val:
                extract_pts(val['poly'])
            else:
                extract_pts(val)
    else:
        for poly in rooms_dict:
            extract_pts(poly)
            
    if not all_pts: return (0, 100, 0, 100)
    min_x = min(pt[0] for pt in all_pts)
    max_x = max(pt[0] for pt in all_pts)
    min_y = min(pt[1] for pt in all_pts)
    max_y = max(pt[1] for pt in all_pts)
    return min_x, max_x, min_y, max_y

def apply_manual_transform(fs_rooms_base, manual_data):
    tx = manual_data.get('translate_x', 0)
    ty = manual_data.get('translate_y', 0)
    s = manual_data.get('scale_aspect', 1)
    sx = manual_data.get('scale_x', 1)
    sy = manual_data.get('scale_y', 1)
    r = manual_data.get('rotate', 0)
    
    totalSx = s * sx
    totalSy = s * sy
    
    min_x, max_x, min_y, max_y = get_bounds(fs_rooms_base)
    fsCx = (min_x + max_x) / 2.0
    fsCy = (min_y + max_y) / 2.0
    
    rad = math.radians(r)
    cosR = math.cos(rad)
    sinR = math.sin(rad)
    
    rotMinX = float('inf'); rotMaxX = -float('inf')
    rotMinY = float('inf'); rotMaxY = -float('inf')
    
    for geom in fs_rooms_base.values():
        if geom.is_empty: continue
        geoms_to_check = geom.geoms if geom.geom_type == 'MultiPolygon' else [geom]
        for p in geoms_to_check:
            for px, py in p.exterior.coords:
                nx = fsCx + (px - fsCx) * cosR - (py - fsCy) * sinR
                ny = fsCy + (px - fsCx) * sinR + (py - fsCy) * cosR
                if nx < rotMinX: rotMinX = nx
                if nx > rotMaxX: rotMaxX = nx
                if ny < rotMinY: rotMinY = ny
                if ny > rotMaxY: rotMaxY = ny
            
    anchorX = rotMinX
    anchorY = rotMaxY
    
    aligned_rooms = {}
    for k, geom in fs_rooms_base.items():
        if geom.is_empty:
            aligned_rooms[k] = geom
            continue
            
        geom = rotate(geom, r, origin=Point(fsCx, fsCy))
        geom = scale(geom, xfact=totalSx, yfact=totalSy, origin=Point(anchorX, anchorY))
        geom = translate(geom, xoff=tx, yoff=-ty)
        
        aligned_rooms[k] = geom
        
    return aligned_rooms

def align_floor_plans(fs_rooms, bms_rooms, identifier=None, manual_transform=None):
    bms_polys = []
    for item in bms_rooms.values():
        if not item['poly'].is_empty:
            bms_polys.append(item['poly'])
    
    fs_mirrored = {}
    fs_bounds = get_bounds(fs_rooms)
    fs_centroid = ((fs_bounds[0] + fs_bounds[1])/2.0, (fs_bounds[2] + fs_bounds[3])/2.0)
    for k, item in fs_rooms.items():
        if not item['poly'].is_empty:
            fs_mirrored[k] = scale(item['poly'], xfact=1.0, yfact=-1.0, origin=fs_centroid)
        else:
            fs_mirrored[k] = Polygon()

    if not bms_polys:
        return fs_mirrored, get_bounds(bms_rooms), fs_mirrored, manual_transform

    if manual_transform:
        print(f"    ⚡ Applying manual alignment.")
        aligned_fs = apply_manual_transform(fs_mirrored, manual_transform)
        return aligned_fs, get_bounds(bms_polys), fs_mirrored, manual_transform

    print(f"    ⚠️ No manual alignment found. Defaulting to unaligned overlay.")
    return fs_mirrored, get_bounds(bms_polys), fs_mirrored, None

def format_svg_polygon(geom, class_name, feature_id, label, data_dict, text_color):
    if geom.is_empty: return ""
    
    cx, cy = geom.centroid.x, geom.centroid.y
    data_dict['_cx'] = cx
    data_dict['_cy'] = cy
    info_json = html.escape(json.dumps(data_dict))
    
    geoms = geom.geoms if geom.geom_type == 'MultiPolygon' else [geom]
    
    elements = ["<g>"]
    for i, p in enumerate(geoms):
        if p.is_empty: continue
        points_str = " ".join([f"{x},{y}" for x, y in p.exterior.coords])
        dom_id = f"{class_name}-{feature_id}-{i}"
        
        elements.append(f'<polygon id="{dom_id}" data-feature-id="{feature_id}" points="{points_str}" class="{class_name}" data-info="{info_json}"></polygon>')
        
    elements.append(f'<text x="{cx}" y="{cy}" fill="{text_color}" data-cx="{cx}" data-cy="{cy}">{label}</text>')
    elements.append("</g>")
    
    return "\n".join(elements)

def build_and_save_html(aligned_fs_polys, bms_bounds, fs_rooms, bms_rooms, fs_mirrored, output_filename, identifier, manual_transform=None):
    mapping = {}
    
    for fs_id, auto_poly in aligned_fs_polys.items():
        mapped_bms_zones = []
        for bms_id, bms_item in bms_rooms.items():
            bms_poly = bms_item['poly']
            if auto_poly.intersects(bms_poly):
                overlap_area = auto_poly.intersection(bms_poly).area
                if (overlap_area / auto_poly.area > 0.50) or (overlap_area / bms_poly.area > 0.50):
                    mapped_bms_zones.append(bms_id)
        
        if mapped_bms_zones:
            mapping[fs_id] = mapped_bms_zones
        else:
            mapping[fs_id] = ["Not Served"]

    mapping_json = json.dumps(mapping)

    render_fs_rooms = {k: {'poly': fs_mirrored[k], 'data': fs_rooms[k]['data']} for k in fs_mirrored.keys() if k in fs_rooms}
    
    fs_min_x, fs_max_x, fs_min_y, fs_max_y = get_bounds(render_fs_rooms)
    fs_cx = (fs_min_x + fs_max_x) / 2.0
    fs_cy = (fs_min_y + fs_max_y) / 2.0

    fin_min_x, fin_max_x, fin_min_y, fin_max_y = get_bounds(aligned_fs_polys)

    if manual_transform:
        init_tx = manual_transform.get('translate_x', 0)
        init_ty = manual_transform.get('translate_y', 0)
        init_s = manual_transform.get('scale_aspect', 1)
        init_sx = manual_transform.get('scale_x', 1)
        init_sy = manual_transform.get('scale_y', 1)
        init_r = manual_transform.get('rotate', 0)
    else:
        init_tx, init_ty, init_r = 0, 0, 0
        init_s, init_sx, init_sy = 1, 1, 1

    transform_data = {
        'floor_name': identifier,
        'translate_x': init_tx,
        'translate_y': init_ty,
        'scale_aspect': init_s,
        'scale_x': init_sx,
        'scale_y': init_sy,
        'rotate': init_r
    }

    fs_svg_elements = []
    all_fs_pts_list = []
    for fs_id, item in render_fs_rooms.items():
        label = fs_id.split('-')[-1]
        fs_svg_elements.append(format_svg_polygon(item['poly'], "fs-poly", fs_id, label, item['data'], "#8b0000"))
        if not item['poly'].is_empty:
            geoms_to_check = item['poly'].geoms if item['poly'].geom_type == 'MultiPolygon' else [item['poly']]
            for p in geoms_to_check:
                all_fs_pts_list.extend([[pt[0], pt[1]] for pt in p.exterior.coords])
            
    fs_all_pts_json = json.dumps(all_fs_pts_list)

    bms_svg_elements = []
    for bms_id, item in bms_rooms.items():
        label = bms_id.split('_')[-1]
        bms_svg_elements.append(format_svg_polygon(item['poly'], "bms-poly", bms_id, label, item['data'], "#000080"))

    building_prefix = identifier

    export_mapping = []
    table_rows = []
    for fs_id in sorted(mapping.keys()):
        short_fs_id = fs_id.replace(f"{building_prefix}-", "") if fs_id.startswith(building_prefix) else fs_id
        
        if mapping[fs_id] == ["Not Served"]:
            table_rows.append(f"<tr><td><a href=\"javascript:void(0)\" onclick=\"highlightFeature('fs-poly', '{fs_id}')\">{short_fs_id}</a></td><td>Not Served</td></tr>")
        else:
            bms_links = [f'<a href="javascript:void(0)" onclick="highlightFeature(\'bms-poly\', \'{bms_id}\')">{bms_id}</a>' for bms_id in mapping[fs_id]]
            table_rows.append(f"<tr><td><a href=\"javascript:void(0)\" onclick=\"highlightFeature('fs-poly', '{fs_id}')\">{short_fs_id}</a></td><td>{', '.join(bms_links)}</td></tr>")
        
        export_mapping.append((short_fs_id, ", ".join(mapping[fs_id])))

    all_x = [fin_min_x, fin_max_x, bms_bounds[0], bms_bounds[1]]
    all_y = [fin_min_y, fin_max_y, bms_bounds[2], bms_bounds[3]]
    vb_min_x, vb_max_x = min(all_x), max(all_x)
    vb_min_y, vb_max_y = min(all_y), max(all_y)

    width = vb_max_x - vb_min_x
    height = vb_max_y - vb_min_y
    padding = max(width, height) * 0.1
    if padding <= 0: padding = 10
    viewbox = f"{vb_min_x - padding} {vb_min_y - padding} {width + padding*2} {height + padding*2}"

    with open("interactive_template.html", "r") as f:
        html_template = f.read()

    html_content = html_template.format(
        building_prefix=building_prefix,
        init_tx=init_tx,
        init_ty=init_ty,
        init_s=init_s,
        init_sx=init_sx,
        init_sy=init_sy,
        init_r=init_r,
        bms_svg_elements="\n".join(bms_svg_elements),
        fs_svg_elements="\n".join(fs_svg_elements),
        viewbox=viewbox,
        table_rows="\n".join(table_rows),
        fs_cx=fs_cx,
        fs_cy=fs_cy,
        fs_all_pts_json=fs_all_pts_json,
        mapping_json=mapping_json
    )

    with open(output_filename, 'w', encoding='utf-8') as f:
        f.write(html_content)
        
    return export_mapping, transform_data

# MISSING WRAPPER FUNCTION RESTORED HERE
def generate_interactive_html(fs_svg, bms_svg, output_filename="interactive_map.html", identifier=None, manual_transform=None):
    fs_rooms = extract_fs_rooms(fs_svg)
    bms_rooms = extract_bms_rooms(bms_svg)
    
    aligned_polys, bms_bounds, fs_mirrored, man_trans = align_floor_plans(fs_rooms, bms_rooms, identifier=identifier, manual_transform=manual_transform)
    
    export_mapping, transform_data = build_and_save_html(aligned_polys, bms_bounds, fs_rooms, bms_rooms, fs_mirrored, output_filename, identifier, man_trans)
    
    return export_mapping, transform_data

def generate_xlsx_report(all_floor_mappings, unmapped_bms, output_xlsx_path):
    wb = openpyxl.Workbook()
    
    ws_bms = wb.active
    ws_bms.title = "Unmapped BMS"
    ws_bms.append(["Unmapped BMS Files"])
    for f in unmapped_bms:
        ws_bms.append([f])
        
    ws_plx = wb.create_sheet(title="PLX Export")
    ws_plx.append(["space_id", "equipment_name", "floor"])
    
    for identifier, mappings in all_floor_mappings.items():
        parts = re.split(r'[-_]', identifier)
        floor_val = parts[-1] if parts else ""
        
        id_parts = identifier.split('-')
        site_prefix = f"{id_parts[0]}-{id_parts[1]}" if len(id_parts) >= 2 else identifier
        
        for room, eq_str in mappings:
            if not eq_str.strip():
                continue
                
            equipments = [e.strip() for e in eq_str.split(',')]
            for eq in equipments:
                if eq:
                    if room.startswith(site_prefix):
                        combined_room = room
                    else:
                        combined_room = f"{identifier}-{room}"
                        
                    ws_plx.append([combined_room, eq, floor_val])
                    
    wb.save(output_xlsx_path)
    print(f"\n✅ Generated Master XLSX Report: {output_xlsx_path}")

def process_directories(fs_dir, bms_dir, output_dir, test_identifiers=None, manual_alignments_path=None, manual_mappings_path=None):
    if not os.path.exists(fs_dir):
        print(f"❌ Error: Floor Scope directory not found at '{fs_dir}'")
        return
    if not os.path.exists(bms_dir):
        print(f"❌ Error: BMS directory not found at '{bms_dir}'")
        return

    os.makedirs(output_dir, exist_ok=True)
    manual_alignments = load_manual_alignments(manual_alignments_path)
    manual_mappings = load_manual_mappings(manual_mappings_path)

    fs_files = [f for f in os.listdir(fs_dir) if f.lower().endswith('.svg')]
    bms_files = [f for f in os.listdir(bms_dir) if f.lower().endswith('.svg')]

    fs_files_dict = {}
    for f in fs_files:
        identifier = f
        if identifier.startswith('floorscope_'):
            identifier = identifier[len('floorscope_'):]
        identifier = identifier[:-4]
        fs_files_dict[identifier] = f  

    bms_files_dict = {}
    for f in bms_files:
        identifier = f
        if identifier.startswith('bms_'):
            identifier = identifier[len('bms_'):]
        identifier = identifier[:-4]
        bms_files_dict[identifier] = f

    matched_pairs = {}
    unmapped_bms = []

    for bms_ident, bms_file in bms_files_dict.items():
        fs_target = bms_ident
        
        if manual_mappings and bms_ident in manual_mappings:
            mapping_data = manual_mappings[bms_ident]
            exec_flag = mapping_data['execute']
            
            if exec_flag in ['BLACKLIST', 'NO', 'TBD']:
                continue 
                
            if mapping_data['fs_map']:
                fs_target = mapping_data['fs_map']
                
        if fs_target in fs_files_dict:
            matched_pairs[bms_ident] = {
                'fs': fs_files_dict[fs_target],
                'bms': bms_file
            }
        else:
            unmapped_bms.append(bms_file)

    if test_identifiers:
        matched_pairs = {k: v for k, v in matched_pairs.items() if k in test_identifiers}
        if not matched_pairs:
            print(f"⚠️ None of the requested test identifiers ({', '.join(test_identifiers)}) were found in the directories.")
            return

    all_floor_mappings = {}
    all_transforms = {}
    successful_matches = 0

    total_valid_pairs = len(matched_pairs)
    current_pair_num = 0

    for identifier, paths in matched_pairs.items():
        current_pair_num += 1
        print(f"\n🔄 Processing pair ({current_pair_num}/{total_valid_pairs}): {identifier}...")
        
        fs_path = os.path.join(fs_dir, paths['fs'])
        bms_path = os.path.join(bms_dir, paths['bms'])
        
        with open(fs_path, 'r', encoding='utf-8') as f1:
            fs_data = f1.read()
        with open(bms_path, 'r', encoding='utf-8') as f2:
            bms_data = f2.read()

        output_filename = os.path.join(output_dir, f"{identifier}.html")
        manual_transform = manual_alignments.get(identifier)

        try:
            export_data, transform_data = generate_interactive_html(
                fs_data, 
                bms_data, 
                output_filename=output_filename,
                identifier=identifier,
                manual_transform=manual_transform
            )
            all_floor_mappings[identifier] = export_data
            all_transforms[identifier] = transform_data
            successful_matches += 1
            print(f"✅ Generated Interactive HTML: {output_filename}")
        except Exception as e:
            print(f"❌ Failed processing {identifier}: {e}")
            
    if not test_identifiers and (all_floor_mappings or unmapped_bms):
        xlsx_path = os.path.join(output_dir, "master_mapping_report.xlsx")
        generate_xlsx_report(all_floor_mappings, unmapped_bms, xlsx_path)

    for identifier, data in all_transforms.items():
        manual_alignments[identifier] = data

    js_content = f"const ALL_ALIGNMENTS = {json.dumps(manual_alignments)};"
    with open(os.path.join(output_dir, "all_alignments_data.js"), "w", encoding="utf-8") as f:
        f.write(js_content)

    print("\n" + "="*50)
    print("📊 PROCESSING SUMMARY")
    print("="*50)
    if not test_identifiers:
        print(f"📁 Floor Scope folder: {len(fs_files)} valid SVG file(s) found.")
        print(f"📁 BMS folder:         {len(bms_files)} valid SVG file(s) found.")
    print(f"✅ Successfully paired and processed: {successful_matches} file(s).")
    if not test_identifiers:
        print(f"⚠️ Unmapped BMS files: {len(unmapped_bms)}")
    print("="*50)

def str2bool(v):
    if isinstance(v, bool): return v
    if v.lower() in ('yes', 'true', 't', 'y', '1'): return True
    elif v.lower() in ('no', 'false', 'f', 'n', '0'): return False
    else: raise argparse.ArgumentTypeError('Boolean value expected.')

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Unify Floorscope and BMS floor plans.")
    parser.add_argument('--test', nargs='+', help="List of identifiers to process (comma or space separated)")
    parser.add_argument('--manual_alignments', type=str, default=None, help="Path to manual_alignments.xlsx file to bypass auto-alignment")
    parser.add_argument('--manual_mappings', type=str, default=None, help="Path to manual_mappings.xlsx file to override auto-pairing or blacklist floors")
    parser.add_argument('--single_floor_match', type=str2bool, default=False, help="Prompt for a single floor code to process and ignore all others")
    args = parser.parse_args()

    test_identifiers = []
    
    if args.single_floor_match:
        floor_code = input("\nEnter the floor code to match (e.g., US-MTV-1015-1): ").strip()
        if floor_code:
            if floor_code.lower().startswith('bms_'): floor_code = floor_code[4:]
            if floor_code.lower().startswith('floorscope_'): floor_code = floor_code[11:]
            if floor_code.lower().endswith('.svg'): floor_code = floor_code[:-4]
            test_identifiers = [floor_code]
        else:
            print("❌ No floor code entered. Exiting.")
            exit(1)
            
    elif args.test:
        combined = " ".join(args.test)
        test_identifiers = [x.strip() for x in combined.replace(',', ' ').split() if x.strip()]

    # Explicitly define directories
    root_dir = "/usr/local/google/home/aadalen/Documents/floor-plan-overlay"
    fs_dir = os.path.join(root_dir, "floorscope_svgs")
    bms_dir = os.path.join(root_dir, "bms_svgs")
    out_dir = os.path.join(root_dir, "interactive_floor_plans")
    
    if not args.single_floor_match:
        if os.path.exists(out_dir):
            print(f"🧹 Clearing previous outputs to prevent data mixing...")
            shutil.rmtree(out_dir)
            
    os.makedirs(out_dir, exist_ok=True)
    
    default_alignments_path = os.path.join(root_dir, "all_alignments.xlsx")
    active_alignments_path = args.manual_alignments if args.manual_alignments else default_alignments_path

    process_directories(
        fs_dir, 
        bms_dir, 
        out_dir, 
        test_identifiers, 
        active_alignments_path,
        args.manual_mappings
    )