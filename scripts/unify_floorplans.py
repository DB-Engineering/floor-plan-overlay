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
        
        for poly_match in re.finditer(r'<polygon[^>]*points="([^"]+)"', inner_svg):
            points_str = poly_match.group(1).replace(',', ' ')
            coords = [float(x) for x in points_str.split()]
            if len(coords) >= 6:
                pts = [(coords[i], coords[i+1]) for i in range(0, len(coords)-1, 2)]
                polys.append(make_valid_polygon(pts))
                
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

        for path_match in re.finditer(r'<path[^>]*d="([^"]+)"', inner_svg):
            d = path_match.group(1)
            coords = [float(x) for x in re.findall(r'[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?', d)]
            if len(coords) >= 6:
                pts = [(coords[i], coords[i+1]) for i in range(0, len(coords)-1, 2)]
                polys.append(make_valid_polygon(pts))

        if not polys: continue
        combined_poly = unary_union(polys).buffer(0)
        
        cls_match = re.search(r'space-class="([^"]*)"', inner_svg)
        title_match = re.search(r'<title>(.*?)</title>', inner_svg, re.DOTALL)
        
        area_match = re.search(r'data-measured-area="([^"]*)"', g_attrs + " " + inner_svg)
        area_str = "N/A"
        if area_match:
            raw_area = area_match.group(1)
            area_str = raw_area.split('(')[0].strip().replace('²', '<sup>2</sup>')
        
        data = {
            "Layer": "Floor Scope",
            "Room ID": room_id,
            "Space Class": cls_match.group(1) if cls_match else "N/A",
            "Title": title_match.group(1).replace('\n', ' | ') if title_match else "",
            "Area": area_str
        }
        
        if room_id in rooms:
            existing_poly = rooms[room_id]['poly']
            merged = unary_union([existing_poly, combined_poly]).buffer(0)
            rooms[room_id]['poly'] = merged
        else:
            rooms[room_id] = {'poly': combined_poly, 'data': data}
            
    return rooms

def extract_bms_rooms(svg_content):
    room_raw_polys = {}
    room_data = {}
    
    for g_match in re.finditer(r'<g\s+([^>]*class="[^"]*bms-room[^"]*"[^>]*)>', svg_content):
        g_attrs = g_match.group(1)
        id_match = re.search(r'id="([^"]+)"', g_attrs)
        if not id_match: continue
            
        room_id = id_match.group(1)
        
        if room_id.lower() in ['unknown', 'none', 'null', 'n/a']:
            continue
            
        g_end = svg_content.find('</g>', g_match.end())
        if g_end == -1: continue
        
        inner_svg = svg_content[g_match.end():g_end]
        polys = []
        
        for poly_match in re.finditer(r'<polygon[^>]*points="([^"]+)"', inner_svg):
            points_str = poly_match.group(1).replace(',', ' ')
            coords = [float(x) for x in points_str.split()]
            if len(coords) >= 6:
                pts = [(coords[i], coords[i+1]) for i in range(0, len(coords)-1, 2)]
                polys.append(make_valid_polygon(pts))
                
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

        for path_match in re.finditer(r'<path[^>]*d="([^"]+)"', inner_svg):
            d = path_match.group(1)
            coords = [float(x) for x in re.findall(r'[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?', d)]
            if len(coords) >= 6:
                pts = [(coords[i], coords[i+1]) for i in range(0, len(coords)-1, 2)]
                polys.append(make_valid_polygon(pts))

        valid_polys = []
        for p in polys:
            if p.is_empty: continue
            minx, miny, maxx, maxy = p.bounds
            poly_width = maxx - minx
            poly_height = maxy - miny
            bbox_area = poly_width * poly_height
            
            is_diamond = False
            if bbox_area > 0:
                area_ratio = p.area / bbox_area
                is_diamond = area_ratio <= 0.6
                
            if p.area < 150 and poly_width < 25 and poly_height < 25 and is_diamond:
                continue
                
            if p.area > 5:
                valid_polys.append(p)
                
        if not valid_polys: continue

        name_match = re.search(r'data-name="([^"]*)"', g_attrs)
        data = {
            "Layer": "BMS HVAC",
            "Zone ID": room_id,
            "Data Name": name_match.group(1) if name_match else "N/A"
        }
        
        if room_id not in room_raw_polys:
            room_raw_polys[room_id] = []
            room_data[room_id] = data
            
        for p in valid_polys:
            sig = (round(p.area, 2), round(p.centroid.x, 2), round(p.centroid.y, 2))
            if not any((round(existing.area, 2), round(existing.centroid.x, 2), round(existing.centroid.y, 2)) == sig for existing in room_raw_polys[room_id]):
                room_raw_polys[room_id].append(p)

    sig_to_rooms = {}
    for r_id, p_list in room_raw_polys.items():
        for p in p_list:
            sig = (round(p.area, 2), round(p.centroid.x, 2), round(p.centroid.y, 2))
            if sig not in sig_to_rooms:
                sig_to_rooms[sig] = set()
            sig_to_rooms[sig].add(r_id)

    for sig, r_ids in sig_to_rooms.items():
        if len(r_ids) > 1:
            counts = {r: len(room_raw_polys[r]) for r in r_ids}
            min_count = min(counts.values())
            
            for r in list(r_ids):
                if counts[r] > min_count:
                    room_raw_polys[r] = [
                        p for p in room_raw_polys[r] 
                        if (round(p.area, 2), round(p.centroid.x, 2), round(p.centroid.y, 2)) != sig
                    ]

    rooms = {}
    for r_id, p_list in room_raw_polys.items():
        if not p_list: continue
        combined_poly = unary_union(p_list).buffer(0)
        if combined_poly.is_empty: continue
        
        rooms[r_id] = {'poly': combined_poly, 'data': room_data[r_id]}
        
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
            
            floor_name = str(data.get('floor_name', '')).strip()
            if floor_name.lower().startswith('bms_'): 
                floor_name = floor_name[4:]
            if floor_name.lower().endswith('.svg'): 
                floor_name = floor_name[:-4]
                
            alignments[floor_name] = {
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
        
        fn_idx = -1
        if 'bms_floor_name' in headers:
            fn_idx = headers.index('bms_floor_name')
        elif 'floor_name' in headers:
            fn_idx = headers.index('floor_name')
            
        ex_idx = headers.index('execute_mapping') if 'execute_mapping' in headers else -1
        fs_idx = headers.index('floorscope_mapping') if 'floorscope_mapping' in headers else -1
        
        if fn_idx == -1 or ex_idx == -1:
            print(f"⚠️ Warning: Floor name or 'execute_mapping' missing in {file_path}")
            return mappings
            
        for row in ws.iter_rows(min_row=2, values_only=True):
            floor_name = str(row[fn_idx]).strip() if row[fn_idx] is not None else ""
            fs_map = str(row[fs_idx]).strip() if fs_idx != -1 and row[fs_idx] is not None else ""
            execute_flag = str(row[ex_idx]).strip().upper() if ex_idx != -1 and row[ex_idx] is not None else ""
            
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

def apply_manual_transform(bms_rooms_base, manual_data):
    tx = manual_data.get('translate_x', 0)
    ty = manual_data.get('translate_y', 0)
    s = manual_data.get('scale_aspect', 1)
    sx = manual_data.get('scale_x', 1)
    sy = manual_data.get('scale_y', 1)
    r = manual_data.get('rotate', 0)
    
    totalSx = s * sx
    totalSy = s * sy
    
    min_x, max_x, min_y, max_y = get_bounds(bms_rooms_base)
    bmsCx = (min_x + max_x) / 2.0
    bmsCy = (min_y + max_y) / 2.0
    
    rad = math.radians(r)
    cosR = math.cos(rad)
    sinR = math.sin(rad)
    
    rotMinX = float('inf'); rotMaxX = -float('inf')
    rotMinY = float('inf'); rotMaxY = -float('inf')
    
    for geom in bms_rooms_base.values():
        if geom.is_empty: continue
        geoms_to_check = geom.geoms if geom.geom_type == 'MultiPolygon' else [geom]
        for p in geoms_to_check:
            for px, py in p.exterior.coords:
                nx = bmsCx + (px - bmsCx) * cosR - (py - bmsCy) * sinR
                ny = bmsCy + (px - bmsCx) * sinR + (py - bmsCy) * cosR
                if nx < rotMinX: rotMinX = nx
                if nx > rotMaxX: rotMaxX = nx
                if ny < rotMinY: rotMinY = ny
                if ny > rotMaxY: rotMaxY = ny
            
    anchorX = rotMinX
    anchorY = rotMaxY
    
    aligned_rooms = {}
    for k, geom in bms_rooms_base.items():
        if geom.is_empty:
            aligned_rooms[k] = geom
            continue
            
        geom = rotate(geom, r, origin=Point(bmsCx, bmsCy))
        geom = scale(geom, xfact=totalSx, yfact=totalSy, origin=Point(anchorX, anchorY))
        geom = translate(geom, xoff=tx, yoff=-ty)
        
        aligned_rooms[k] = geom
        
    return aligned_rooms

def align_floor_plans(fs_rooms, bms_rooms, manual_transform=None):
    bms_polys_dict = {k: v['poly'] for k, v in bms_rooms.items() if not v['poly'].is_empty}
    
    fs_mirrored = {}
    fs_bounds = get_bounds(fs_rooms)
    fs_centroid = ((fs_bounds[0] + fs_bounds[1])/2.0, (fs_bounds[2] + fs_bounds[3])/2.0)
    for k, item in fs_rooms.items():
        if not item['poly'].is_empty:
            fs_mirrored[k] = scale(item['poly'], xfact=1.0, yfact=-1.0, origin=fs_centroid)
        else:
            fs_mirrored[k] = Polygon()

    if not bms_polys_dict:
        return fs_mirrored, get_bounds(bms_rooms), bms_rooms, manual_transform

    if manual_transform:
        aligned_bms = apply_manual_transform(bms_polys_dict, manual_transform)
        bms_rooms_aligned = {k: {'poly': aligned_bms.get(k, Polygon()), 'data': v['data']} for k, v in bms_rooms.items()}
        return fs_mirrored, get_bounds(bms_rooms_aligned), bms_rooms_aligned, manual_transform

    return fs_mirrored, get_bounds(bms_polys_dict), bms_rooms, None

def hole_punch_bms_rooms(bms_rooms_dict):
    """
    Performs native hole punching (smallest to largest) while grouping
    exact/near-exact duplicate polygons together so twin zones do not
    erase each other. Returns (punched_polys, duplicate_groups).
    """
    valid_polys = {}
    for rm_id, bms_item in bms_rooms_dict.items():
        poly = bms_item['poly']
        if not poly.is_empty and not poly.is_valid:
            poly = poly.buffer(0)
        valid_polys[rm_id] = poly

    sorted_ids = sorted(valid_polys.keys(), key=lambda k: (valid_polys[k].area, k))

    visited = set()
    groups = []
    for i, rm_id in enumerate(sorted_ids):
        if rm_id in visited:
            continue
        poly_a = valid_polys[rm_id]
        group = [rm_id]
        visited.add(rm_id)
        if not poly_a.is_empty and poly_a.area > 0:
            for other_id in sorted_ids[i + 1:]:
                if other_id in visited:
                    continue
                poly_b = valid_polys[other_id]
                if poly_b.is_empty or poly_b.area <= 0:
                    continue
                if (poly_b.area - poly_a.area) / poly_a.area > 0.01:
                    break
                try:
                    sym_diff = poly_a.symmetric_difference(poly_b).area
                    if sym_diff / max(poly_a.area, poly_b.area) < 0.01:
                        group.append(other_id)
                        visited.add(other_id)
                except Exception:
                    pass
        groups.append(group)

    punched_polys = {}
    duplicate_groups = {}
    accumulated_poly = Polygon()

    for group in groups:
        if len(group) > 1:
            for rm_id in group:
                duplicate_groups[rm_id] = [other for other in group if other != rm_id]

        group_polys_to_add = []
        for rm_id in group:
            poly = valid_polys[rm_id]
            if poly.is_empty:
                punched_polys[rm_id] = poly
                continue
            if accumulated_poly.is_empty:
                punched_polys[rm_id] = poly
            else:
                try:
                    punched_polys[rm_id] = poly.difference(accumulated_poly)
                except Exception:
                    punched_polys[rm_id] = poly
            group_polys_to_add.append(poly)

        if group_polys_to_add:
            try:
                if accumulated_poly.is_empty:
                    accumulated_poly = unary_union(group_polys_to_add)
                else:
                    accumulated_poly = unary_union([accumulated_poly] + group_polys_to_add)
                if not accumulated_poly.is_valid:
                    accumulated_poly = accumulated_poly.buffer(0)
            except Exception:
                pass

    return punched_polys, duplicate_groups

def format_svg_feature(visual_geom, math_geom, class_name, feature_id, label, data_dict, text_color):
    if visual_geom.is_empty: return ""
    
    cx, cy = math_geom.centroid.x, math_geom.centroid.y
    data_dict['_cx'] = cx
    data_dict['_cy'] = cy
    info_json = html.escape(json.dumps(data_dict))
    
    v_geoms = visual_geom.geoms if visual_geom.geom_type in ['MultiPolygon', 'GeometryCollection'] else [visual_geom]
    v_geoms = [g for g in v_geoms if g.geom_type == 'Polygon']
    
    path_parts = []
    for p in v_geoms:
        ext = list(p.exterior.coords)
        path_parts.append("M " + " L ".join([f"{x},{y}" for x, y in ext]) + " Z")
        for interior in p.interiors:
            int_coords = list(interior.coords)
            path_parts.append("M " + " L ".join([f"{x},{y}" for x, y in int_coords]) + " Z")
    d_str = " ".join(path_parts)
    
    m_geoms = math_geom.geoms if math_geom.geom_type in ['MultiPolygon', 'GeometryCollection'] else [math_geom]
    m_geoms = [g for g in m_geoms if g.geom_type == 'Polygon']
    rings = []
    for p in m_geoms:
        rings.append([[float(x), float(y)] for x, y in p.exterior.coords])
    raw_rings_json = html.escape(json.dumps(rings))
    
    elements = ["<g>"]
    elements.append(f'<path id="{class_name}-{feature_id}" data-feature-id="{feature_id}" class="{class_name}" d="{d_str}" data-raw-rings="{raw_rings_json}" data-info="{info_json}" fill-rule="evenodd"></path>')
    elements.append(f'<text x="{cx}" y="{cy}" fill="{text_color}" data-cx="{cx}" data-cy="{cy}">{label}</text>')
    elements.append("</g>")
    
    return "\n".join(elements)

def build_and_save_html(bms_layers_data, fs_rooms, fs_mirrored, output_filename, fs_ident):
    master_mapping = {}
    fs_details = {}
    
    for fs_id in fs_rooms.keys():
        master_mapping[fs_id] = {}
        raw_area = fs_rooms[fs_id]['data'].get("Area", "N/A")
        area_val = "N/A"
        if raw_area != "N/A":
            num_match = re.search(r'([\d,.]+)', raw_area)
            if num_match:
                try:
                    area_float = float(num_match.group(1).replace(',', ''))
                    area_val = int(area_float) if area_float.is_integer() else area_float
                except ValueError:
                    pass
                    
        fs_details[fs_id] = {
            "space_class": fs_rooms[fs_id]['data'].get("Space Class", "N/A"),
            "area": area_val
        }
        
    bms_data_names = {}
    matched_bms_ids = set()
    bms_misconfig_reasons = {}
    covered_bms_ids = set()
    bms_svg_groups = []
    bms_layer_js_configs = {}
    
    global_bms_min_x, global_bms_max_x = float('inf'), -float('inf')
    global_bms_min_y, global_bms_max_y = float('inf'), -float('inf')
    
    for bms_id, layer_data in bms_layers_data.items():
        bms_rooms_aligned = layer_data['rooms_aligned']
        bms_rooms_raw = layer_data['rooms_raw']
        bounds = layer_data['bounds']
        
        for rm_id, bms_item in bms_rooms_raw.items():
            bms_data_names[rm_id] = bms_item['data'].get("Data Name", "N/A")
            bms_misconfig_reasons.setdefault(rm_id, [])
        
        global_bms_min_x = min(global_bms_min_x, bounds[0])
        global_bms_max_x = max(global_bms_max_x, bounds[1])
        global_bms_min_y = min(global_bms_min_y, bounds[2])
        global_bms_max_y = max(global_bms_max_y, bounds[3])
        
        # --- NATIVE HOLE PUNCHING (MATH - ALIGNED & VISUALS - RAW) ---
        flattened_bms_polys, duplicate_groups = hole_punch_bms_rooms(bms_rooms_aligned)
        visual_bms_polys, _ = hole_punch_bms_rooms(bms_rooms_raw)

        for rm_id, other_ids in duplicate_groups.items():
            bms_misconfig_reasons[rm_id].append(
                f"Duplicate polygon shared with {', '.join(other_ids)}"
            )

        for rm_id, punched_poly in flattened_bms_polys.items():
            raw_poly = bms_rooms_aligned[rm_id]['poly']
            if not raw_poly.is_empty and punched_poly.is_empty:
                covered_bms_ids.add(rm_id)
                bms_misconfig_reasons[rm_id].append(
                    "Completely covered by smaller BMS zone(s) after hole punching"
                )
        # -----------------------------
        
        for fs_id, fs_poly in fs_mirrored.items():
            if not fs_poly.is_valid: 
                fs_poly = fs_poly.buffer(0)
                
            for rm_id, punched_poly in flattened_bms_polys.items():
                if punched_poly.is_empty: continue
                
                if fs_poly.intersects(punched_poly):
                    try:
                        overlap_area = fs_poly.intersection(punched_poly).area
                        # Any overlap > 0 triggers a mapping
                        if overlap_area > 0:
                            master_mapping[fs_id][rm_id] = {
                                "overlap": overlap_area,
                                "bms_area": punched_poly.area
                            }
                            matched_bms_ids.add(rm_id)
                    except Exception:
                        pass
                        
        svg_elements = []
        for rm_id, item in bms_rooms_raw.items():
            label = rm_id.split('_')[-1]
            punched_visual_geom = visual_bms_polys.get(rm_id, item['poly'])
            svg_elements.append(format_svg_feature(punched_visual_geom, item['poly'], "bms-poly", rm_id, label, item['data'], "#000080"))
            
        bms_svg_groups.append(f'<g id="bms-layer-{bms_id}" class="bms-layer-group" style="display:none;">\n' + "\n".join(svg_elements) + '\n</g>')
        
        bms_layer_js_configs[bms_id] = {
            'transform': layer_data['transform'],
            'bounds': bounds,
            'cx': layer_data['cx'],
            'cy': layer_data['cy'],
            'pts': layer_data['raw_pts']
        }

    unassigned_bms_ids = sorted(set(bms_data_names.keys()) - matched_bms_ids)
    for rm_id in unassigned_bms_ids:
        if rm_id not in covered_bms_ids:
            bms_misconfig_reasons[rm_id].append("No overlap with any Floor Scope space")

    def format_misconfigured_flag(rm_id):
        reasons = bms_misconfig_reasons.get(rm_id, [])
        return f"TRUE - {'; '.join(reasons)}" if reasons else "FALSE"
        
    final_mapping = {}
    for fs_id, zones in master_mapping.items():
        final_mapping[fs_id] = []
        if not zones:
            final_mapping[fs_id].append({
                "id": "Not Served", 
                "data_name": "N/A", 
                "space_pct": "N/A", 
                "zone_pct": "N/A",
                "misconfigured_bms": "FALSE"
            })
        else:
            fs_area = fs_mirrored[fs_id].area if fs_id in fs_mirrored else 0
            for rm_id, metrics in zones.items():
                overlap_area = metrics["overlap"]
                bms_area = metrics["bms_area"]
                space_pct = (overlap_area / fs_area * 100) if fs_area > 0 else 0
                zone_pct = (overlap_area / bms_area * 100) if bms_area > 0 else 0
                final_mapping[fs_id].append({
                    "id": rm_id, 
                    "data_name": bms_data_names.get(rm_id, "N/A"), 
                    "space_pct": f"{space_pct:.2f}%",
                    "zone_pct": f"{zone_pct:.2f}%",
                    "misconfigured_bms": format_misconfigured_flag(rm_id)
                })
            final_mapping[fs_id].sort(key=lambda x: x["id"])

    if unassigned_bms_ids:
        final_mapping["Unassigned"] = [
            {
                "id": rm_id,
                "data_name": bms_data_names.get(rm_id, "N/A"),
                "space_pct": "N/A",
                "zone_pct": "0.00%",
                "misconfigured_bms": format_misconfigured_flag(rm_id)
            }
            for rm_id in unassigned_bms_ids
        ]
            
    mapping_json = json.dumps(final_mapping)
    bms_configs_json = json.dumps(bms_layer_js_configs)
    fs_details_json = json.dumps(fs_details)
    
    render_fs_rooms = {k: {'poly': fs_mirrored[k], 'data': fs_rooms[k]['data']} for k in fs_mirrored.keys() if k in fs_rooms}
    
    fs_min_x, fs_max_x, fs_min_y, fs_max_y = get_bounds(render_fs_rooms)
    fs_cx = (fs_min_x + fs_max_x) / 2.0
    fs_cy = (fs_min_y + fs_max_y) / 2.0

    fs_svg_elements = []
    all_fs_pts_list = []
    for fs_id, item in render_fs_rooms.items():
        label = fs_id.split('-')[-1]
        fs_svg_elements.append(format_svg_feature(item['poly'], item['poly'], "fs-poly", fs_id, label, item['data'], "#8b0000"))
        if not item['poly'].is_empty:
            geoms_to_check = item['poly'].geoms if item['poly'].geom_type == 'MultiPolygon' else [item['poly']]
            for p in geoms_to_check:
                if p.geom_type == 'Polygon' and not p.is_empty:
                    all_fs_pts_list.extend([[pt[0], pt[1]] for pt in p.exterior.coords])
            
    fs_all_pts_json = json.dumps(all_fs_pts_list)
    
    export_mapping = []
    table_rows = []
    for fs_id in sorted(final_mapping.keys()):
        if fs_id == "Unassigned":
            continue
        short_fs_id = fs_id.replace(f"{fs_ident}-", "") if fs_id.startswith(fs_ident) else fs_id
        mapping_list = final_mapping[fs_id]
        
        detail = fs_details.get(fs_id, {"space_class": "N/A", "area": "N/A"})
        sc = detail["space_class"]
        ar = detail["area"]
        escaped_fs_id = html.escape(fs_id, quote=True)
        
        if len(mapping_list) == 1 and mapping_list[0]["id"] == "Not Served":
            table_rows.append(f"<tr><td data-full-id=\"{escaped_fs_id}\"><a href=\"javascript:void(0)\" onclick=\"highlightFeature('fs-poly', '{fs_id}')\">{short_fs_id}</a></td><td>Not Served</td></tr>")
            export_mapping.append((short_fs_id, "Not Served", "N/A", "N/A", "N/A", sc, ar, "FALSE"))
        else:
            bms_links = [f'<a href="javascript:void(0)" onclick="highlightFeature(\'bms-poly\', \'{item["id"]}\')">{item["id"]} (Space: {item["space_pct"]} | Zone: {item["zone_pct"]})</a>' for item in mapping_list]
            table_rows.append(f"<tr><td data-full-id=\"{escaped_fs_id}\"><a href=\"javascript:void(0)\" onclick=\"highlightFeature('fs-poly', '{fs_id}')\">{short_fs_id}</a></td><td>{', '.join(bms_links)}</td></tr>")
            
            for item in mapping_list:
                export_mapping.append((short_fs_id, item["id"], item["data_name"], item["space_pct"], item["zone_pct"], sc, ar, item["misconfigured_bms"]))

    if "Unassigned" in final_mapping:
        unassigned_list = final_mapping["Unassigned"]
        bms_links = [f'<a href="javascript:void(0)" onclick="highlightFeature(\'bms-poly\', \'{item["id"]}\')">{item["id"]} (Space: {item["space_pct"]} | Zone: {item["zone_pct"]})</a>' for item in unassigned_list]
        table_rows.append(f"<tr><td>Unassigned</td><td>{', '.join(bms_links)}</td></tr>")
        for item in unassigned_list:
            export_mapping.append(("Unassigned", item["id"], item["data_name"], item["space_pct"], item["zone_pct"], "N/A", "N/A", item["misconfigured_bms"]))

    all_x = [fs_min_x, fs_max_x, global_bms_min_x, global_bms_max_x]
    all_y = [fs_min_y, fs_max_y, global_bms_min_y, global_bms_max_y]
    vb_min_x, vb_max_x = min(all_x), max(all_x)
    vb_min_y, vb_max_y = min(all_y), max(all_y)

    width = vb_max_x - vb_min_x
    height = vb_max_y - vb_min_y
    padding = max(width, height) * 0.1
    if padding <= 0: padding = 10
    viewbox = f"{vb_min_x - padding} {vb_min_y - padding} {width + padding*2} {height + padding*2}"

    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(script_dir)
    template_path = os.path.join(project_root, "html_templates", "interactive_template.html")

    with open(template_path, "r", encoding="utf-8") as f:
        html_template = f.read()

    html_content = html_template \
        .replace("{building_prefix}", str(fs_ident)) \
        .replace("{bms_svg_groups}", "\n".join(bms_svg_groups)) \
        .replace("{fs_svg_elements}", "\n".join(fs_svg_elements)) \
        .replace("{viewbox}", str(viewbox)) \
        .replace("{table_rows}", "\n".join(table_rows)) \
        .replace("{fs_cx}", str(fs_cx)) \
        .replace("{fs_cy}", str(fs_cy)) \
        .replace("{fs_all_pts_json}", str(fs_all_pts_json)) \
        .replace("{mapping_json}", str(mapping_json)) \
        .replace("{bms_configs_json}", str(bms_configs_json)) \
        .replace("{fs_details_json}", str(fs_details_json))

    with open(output_filename, 'w', encoding='utf-8') as f:
        f.write(html_content)
        
    return export_mapping

def generate_xlsx_report(all_floor_mappings, unmapped_bms, output_xlsx_path):
    wb = openpyxl.Workbook()
    
    ws_bms = wb.active
    ws_bms.title = "Unmapped BMS"
    ws_bms.append(["Unmapped BMS Files"])
    for f in unmapped_bms:
        ws_bms.append([f])
        
    ws_plx = wb.create_sheet(title="PLX Export")
    ws_plx.append(["space_id", "equipment_name", "data_name", "floor", "space_overlap_percentage", "zone_overlap_percentage", "space_class", "space_area_sq_ft", "misconfigured_bms"])
    
    for identifier, mappings in all_floor_mappings.items():
        parts = re.split(r'[-_]', identifier)
        floor_val = parts[-1] if parts else ""
        
        id_parts = identifier.split('-')
        site_prefix = f"{id_parts[0]}-{id_parts[1]}" if len(id_parts) >= 2 else identifier
        
        for room, eq, data_name, space_pct, zone_pct, space_class, area, misconfigured_bms in mappings:
            if not eq.strip():
                continue
                
            if room == "Unassigned" or room.startswith(site_prefix):
                combined_room = room
            else:
                combined_room = f"{identifier}-{room}"
                
            ws_plx.append([combined_room, eq, data_name, floor_val, space_pct, zone_pct, space_class, area, misconfigured_bms])
                
    wb.save(output_xlsx_path)
    print(f"\n✅ Generated Master XLSX Report: {output_xlsx_path}")

def extract_space_index_from_html_files(output_dir, html_files):
    """
    Scans generated floor plan HTML files to build a unified space_id search
    index for viewer.html (works for both full and --target_floor runs).
    """
    space_index = []
    marker = "const fsDetails = "

    for html_file in html_files:
        floor_name = html_file[:-5]  # Strip ".html"
        file_path = os.path.join(output_dir, html_file)
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                for line in f:
                    if marker in line:
                        raw_json = line.split(marker, 1)[1].strip()
                        if raw_json.endswith(";"):
                            raw_json = raw_json[:-1]
                        fs_details = json.loads(raw_json)
                        prefix_with_dash = f"{floor_name}-"
                        for fs_id in sorted(fs_details.keys()):
                            short_id = fs_id[len(prefix_with_dash):] if fs_id.startswith(prefix_with_dash) else fs_id
                            space_index.append({
                                "fullId": fs_id,
                                "shortId": short_id,
                                "floor": floor_name,
                                "file": html_file
                            })
                        break
        except Exception as e:
            print(f"⚠️ Could not index spaces from {html_file}: {e}")

    return space_index

def create_viewer(output_dir):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(script_dir)
    
    template_path = os.path.join(project_root, "html_templates", "viewer_template.html")
    
    if not os.path.exists(output_dir):
        print(f"❌ Directory not found: {output_dir}")
        return

    if not os.path.exists(template_path):
        print(f"❌ Template file not found: {template_path}")
        return

    html_files = sorted([
        f for f in os.listdir(output_dir)
        if f.endswith('.html') and f not in ('viewer.html', 'feature_request.html')
    ])

    if not html_files:
        print("⚠️ No HTML floor plans found to add to the viewer.")
        return

    space_index = extract_space_index_from_html_files(output_dir, html_files)
    js_array = json.dumps(html_files)
    space_index_json = json.dumps(space_index)

    with open(template_path, "r", encoding='utf-8') as f:
        html_content = f.read()

    html_content = html_content.replace("__JS_ARRAY__", js_array)
    html_content = html_content.replace("__SPACE_INDEX__", space_index_json)

    output_path = os.path.join(output_dir, "viewer.html")
    with open(output_path, "w", encoding='utf-8') as f:
        f.write(html_content)


    print(f"✅ Viewer created successfully! Indexed {len(html_files)} floor(s) and {len(space_index)} space(s).")
    print(f"Open this file in your browser: {output_path}")

def process_directories(fs_dir, bms_dir, output_dir, target_floor=None, manual_alignments_path=None, manual_mappings_path=None):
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

    fs_to_bms = {}
    unmapped_bms = []

    for bms_ident, bms_file in bms_files_dict.items():
        fs_target = bms_ident
        if manual_mappings and bms_ident in manual_mappings:
            mapping_data = manual_mappings[bms_ident]
            
            if mapping_data['execute'] in ['BLACKLIST', 'NO', 'TBD'] or mapping_data['fs_map'].upper() == 'BLACKLIST':
                continue
                
            if mapping_data['fs_map']: fs_target = mapping_data['fs_map']
                
        if fs_target in fs_files_dict:
            if fs_target not in fs_to_bms: fs_to_bms[fs_target] = []
            fs_to_bms[fs_target].append((bms_ident, bms_file))
        else:
            unmapped_bms.append(bms_file)
            
    if target_floor:
        filtered_fs_to_bms = {}
        if target_floor in fs_to_bms:
            filtered_fs_to_bms[target_floor] = fs_to_bms[target_floor]
        else:
            for fst, bms_list in fs_to_bms.items():
                for bms_id, bms_f in bms_list:
                    if bms_id == target_floor:
                        filtered_fs_to_bms[fst] = [(bms_id, bms_f)]
                        break
        fs_to_bms = filtered_fs_to_bms

    all_floor_mappings = {}
    all_transforms = {}
    successful_matches = 0

    total_groups = len(fs_to_bms)
    current_group_num = 0

    for fs_ident, bms_list in fs_to_bms.items():
        current_group_num += 1
        print(f"\n🔄 Processing group ({current_group_num}/{total_groups}): {fs_ident} with {len(bms_list)} sub-plan(s)...")
        
        fs_path = os.path.join(fs_dir, fs_files_dict[fs_ident])
        with open(fs_path, 'r', encoding='utf-8') as f1:
            fs_data = f1.read()
        fs_rooms = extract_fs_rooms(fs_data)
        
        bms_layers_data = {}
        for bms_id, bms_file in bms_list:
            bms_path = os.path.join(bms_dir, bms_file)
            with open(bms_path, 'r', encoding='utf-8') as f2:
                bms_data = f2.read()
            bms_rooms = extract_bms_rooms(bms_data)
            
            manual_transform = manual_alignments.get(bms_id)
            fs_mirrored, bms_bounds, bms_rooms_aligned, man_trans = align_floor_plans(fs_rooms, bms_rooms, manual_transform=manual_transform)
            
            all_transforms[bms_id] = man_trans if man_trans else {'translate_x': 0, 'translate_y': 0, 'scale_aspect': 1, 'scale_x': 1, 'scale_y': 1, 'rotate': 0}
            
            raw_pts = []
            for item in bms_rooms.values():
                geoms_to_check = item['poly'].geoms if item['poly'].geom_type == 'MultiPolygon' else [item['poly']]
                for p in geoms_to_check:
                    if p.geom_type == 'Polygon' and not p.is_empty:
                        raw_pts.extend([[pt[0], pt[1]] for pt in p.exterior.coords])
            
            raw_bounds = get_bounds(bms_rooms)
            bms_cx = (raw_bounds[0] + raw_bounds[1]) / 2.0
            bms_cy = (raw_bounds[2] + raw_bounds[3]) / 2.0
            
            bms_layers_data[bms_id] = {
                'bounds': bms_bounds,
                'rooms_aligned': bms_rooms_aligned,
                'rooms_raw': bms_rooms,
                'transform': all_transforms[bms_id],
                'cx': bms_cx,
                'cy': bms_cy,
                'raw_pts': raw_pts
            }

        output_filename = os.path.join(output_dir, f"{fs_ident}.html")
        try:
            export_data = build_and_save_html(bms_layers_data, fs_rooms, fs_mirrored, output_filename, fs_ident)
            all_floor_mappings[fs_ident] = export_data
            successful_matches += len(bms_list)
            print(f"✅ Generated Interactive HTML: {output_filename}")
        except Exception as e:
            print(f"❌ Failed processing {fs_ident}: {e}")
            
    if not target_floor and (all_floor_mappings or unmapped_bms):
        xlsx_path = os.path.join(output_dir, "master_mapping_report.xlsx")
        generate_xlsx_report(all_floor_mappings, unmapped_bms, xlsx_path)

    for identifier, data in all_transforms.items():
        manual_alignments[identifier] = data

    js_content = (
        f"const ALL_ALIGNMENTS = {json.dumps(manual_alignments)};\n"
        f"const ALL_BASELINE_MAPPINGS = {json.dumps(all_floor_mappings)};\n\n"
        "// Event listeners injected to bypass x20 inline CSP restrictions\n"
        "document.addEventListener('DOMContentLoaded', function() {\n"
        "    const dlAlignBtn = document.getElementById('download-alignments-btn');\n"
        "    if (dlAlignBtn) {\n"
        "        dlAlignBtn.addEventListener('click', function() {\n"
        "            if (typeof downloadXLSX === 'function') downloadXLSX();\n"
        "        });\n"
        "    }\n"
        "});\n"
    )
    with open(os.path.join(output_dir, "all_alignments_data.js"), "w", encoding="utf-8") as f:
        f.write(js_content)

    x20_config = {
        "headers": {
            "Content-Security-Policy": "default-src 'self' 'unsafe-inline' 'unsafe-eval' https: data: blob:;"
        }
    }
    with open(os.path.join(output_dir, ".x20"), "w", encoding="utf-8") as f:
        json.dump(x20_config, f, indent=2)

    print("\n" + "="*50)
    print("📊 PROCESSING SUMMARY")
    print("="*50)
    if not target_floor:
        print(f"📁 Floor Scope folder: {len(fs_files)} valid SVG file(s) found.")
        print(f"📁 BMS folder:         {len(bms_files)} valid SVG file(s) found.")
    print(f"✅ Successfully paired and processed: {successful_matches} file(s).")
    if not target_floor:
        print(f"⚠️ Unmapped BMS files: {len(unmapped_bms)}")
    print("="*50)
    create_viewer(output_dir)

def str2bool(v):
    if isinstance(v, bool): return v
    if v.lower() in ('yes', 'true', 't', 'y', '1'): return True
    elif v.lower() in ('no', 'false', 'f', 'n', '0'): return False
    else: raise argparse.ArgumentTypeError('Boolean value expected.')

if __name__ == "__main__":
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(script_dir)
    
    parser = argparse.ArgumentParser(description="Unify FloorScope and BMS SVG floor plans.")
    parser.add_argument('--target_floor', default=None, help="Process a specific floor (e.g., US-MTV-47-1)")
    args = parser.parse_args()

    # Hardcoded core directories mapped dynamically from project_root
    fs_dir = os.path.join(project_root, "floorscope_svgs")
    bms_dir = os.path.join(project_root, "bms_svgs")
    output_dir = os.path.join(project_root, "interactive_floor_plans")
    
    # Fixed relative paths for the manual spreadsheets
    manual_alignments_file = os.path.join(project_root, "resource_files", "all_alignments.xlsx")
    manual_mappings_file = os.path.join(project_root, "resource_files", "manual_mappings.xlsx")

    process_directories(
        fs_dir=fs_dir,
        bms_dir=bms_dir,
        output_dir=output_dir,
        target_floor=args.target_floor,
        manual_alignments_path=manual_alignments_file,
        manual_mappings_path=manual_mappings_file
    )