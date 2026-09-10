import os
import re
import json
import html
import math
import argparse
from shapely.geometry import Polygon, LineString, Point
from shapely.affinity import translate, rotate, scale
from shapely.ops import unary_union, polygonize

# Try importing openpyxl up front so it fails fast if missing
try:
    import openpyxl
except ImportError:
    print("❌ Critical Error: The 'openpyxl' library is required to export to XLSX.")
    print("Please install it by running: pip install openpyxl")
    exit(1)

# Try importing matplotlib for JPEG debug images
try:
    import matplotlib.pyplot as plt
    import matplotlib.patches as patches
    MATPLOTLIB_AVAILABLE = True
except ImportError:
    MATPLOTLIB_AVAILABLE = False
    print("⚠️ Warning: 'matplotlib' is missing. JPEG debug images will not be generated.")
    print("To enable JPEG generation, run: pip install matplotlib\n")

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
                
        # 2. Extract Rectangles (Bug #2 Fix)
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
        
        # Bug #1 Fix: Group duplicates into MultiPolygons instead of overwriting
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
                
        # 2. Extract Rectangles (Bug #2 Fix)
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
            
            # Bug #1 Fix: Group duplicates into MultiPolygons instead of overwriting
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

def close_bms_gaps(rooms_dict, gap_threshold):
    if gap_threshold <= 0:
        return rooms_dict
        
    polys = [item['poly'] for item in rooms_dict.values() if not item['poly'].is_empty]
    if not polys:
        return rooms_dict
        
    if gap_threshold > 0:
        print(f"    Closing internal BMS gaps (Threshold: {gap_threshold})...")
        
    orig_union = unary_union(polys)
    buffer_dist = gap_threshold / 2.0
    solid_footprint = orig_union.buffer(buffer_dist, join_style=2).buffer(-buffer_dist, join_style=2)
    
    buffered_polys = {k: item['poly'].buffer(buffer_dist, join_style=2) for k, item in rooms_dict.items() if not item['poly'].is_empty}
    
    lines = []
    for p in buffered_polys.values():
        if p.geom_type == 'MultiPolygon':
            for sub_p in p.geoms:
                lines.append(sub_p.exterior)
                lines.extend(sub_p.interiors)
        else:
            lines.append(p.exterior)
            lines.extend(p.interiors)
        
    merged_lines = unary_union(lines)
    faces = list(polygonize(merged_lines))
    
    room_faces = {k: [] for k in buffered_polys.keys()}
    
    for face in faces:
        best_room = None
        min_dist = float('inf')
        
        for k, orig_item in rooms_dict.items():
            orig_p = orig_item['poly']
            if orig_p.is_empty: continue
            buf_p = buffered_polys[k]
            
            try:
                if buf_p.intersection(face).area > face.area * 0.1:
                    dist = orig_p.distance(face.centroid)
                    if dist < min_dist:
                        min_dist = dist
                        best_room = k
            except Exception:
                continue
                    
        if best_room:
            room_faces[best_room].append(face)
            
    final_rooms = {}
    for k, item in rooms_dict.items():
        faces_for_room = room_faces.get(k, [])
        if faces_for_room:
            merged = unary_union(faces_for_room).buffer(0)
            clipped = merged.intersection(solid_footprint)
            final_rooms[k] = {'poly': clipped, 'data': item['data']}
        else:
            final_rooms[k] = item
            
    return final_rooms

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

def calculate_rotation_score(fs_polys, bms_polys, max_dim):
    fs_lines = []
    for p in fs_polys:
        if p.is_empty: continue
        if p.geom_type == 'MultiPolygon':
            fs_lines.extend([g.boundary for g in p.geoms])
        else:
            fs_lines.append(p.boundary)
            
    bms_lines = []
    for p in bms_polys:
        if p.is_empty: continue
        if p.geom_type == 'MultiPolygon':
            bms_lines.extend([g.boundary for g in p.geoms])
        else:
            bms_lines.append(p.boundary)

    if not fs_lines or not bms_lines: 
        return 0.0

    fs_boundary_union = unary_union(fs_lines)
    bms_boundary_union = unary_union(bms_lines)

    if bms_boundary_union.length == 0: 
        return 0.0

    buffer_radius = max(max_dim * 0.015, 0.1)
    fs_thick_walls = fs_boundary_union.buffer(buffer_radius)
        
    overlap = bms_boundary_union.intersection(fs_thick_walls)
    return overlap.length / bms_boundary_union.length

def get_raycast_points(poly_union, scale_dir, bounds, steps=300):
    min_x, max_x, min_y, max_y = bounds
    pts = {}
    
    span_x = max_x - min_x
    span_y = max_y - min_y
    
    if scale_dir in ['Right', 'Left']:
        dy = span_y / float(steps)
        for i in range(steps + 1):
            y = min_y + i * dy
            ray = LineString([(min_x - span_x * 2, y), (max_x + span_x * 2, y)])
            if poly_union.intersects(ray):
                inter = poly_union.intersection(ray)
                if not inter.is_empty:
                    x_val = inter.bounds[2] if scale_dir == 'Right' else inter.bounds[0]
                    pts[i] = (x_val, y)
                    
    elif scale_dir in ['Bottom', 'Top']:
        dx = span_x / float(steps)
        for i in range(steps + 1):
            x = min_x + i * dx
            ray = LineString([(x, min_y - span_y * 2), (x, max_y + span_y * 2)])
            if poly_union.intersects(ray):
                inter = poly_union.intersection(ray)
                if not inter.is_empty:
                    y_val = inter.bounds[3] if scale_dir == 'Bottom' else inter.bounds[1]
                    pts[i] = (y_val, x)
                    
    return pts

def trim_raycast_points(pts, crop_percent=0.05):
    if not pts: return {}
    keys = sorted(list(pts.keys()))
    trim_count = int(len(keys) * crop_percent)
    if trim_count == 0: return pts
    trimmed_keys = keys[trim_count:-trim_count] if trim_count > 0 else keys
    return {k: pts[k] for k in trimmed_keys}

def filter_bms_perimeter_to_bbox(bms_pts, scale_dir, bounds, max_dim, tolerance_pct=0.03):
    min_x, max_x, min_y, max_y = bounds
    threshold = max(max_dim * tolerance_pct, 1.0) 
    
    if scale_dir == 'Right': target_edge = max_x
    elif scale_dir == 'Left': target_edge = min_x
    elif scale_dir == 'Bottom': target_edge = max_y
    elif scale_dir == 'Top': target_edge = min_y
    else: return bms_pts
    
    filtered = {}
    for k, (hit_val, cross) in bms_pts.items():
        if abs(hit_val - target_edge) <= threshold:
            filtered[k] = (hit_val, cross)
            
    return filtered

def plot_geom(ax, geom, color, alpha=0.6, linewidth=1, fill=False):
    if geom.geom_type == 'Polygon':
        x, y = geom.exterior.xy
        if fill: ax.fill(x, y, color=color, alpha=alpha)
        else: ax.plot(x, y, color=color, alpha=alpha, linewidth=linewidth)
    elif geom.geom_type == 'MultiPolygon':
        for poly in geom.geoms:
            x, y = poly.exterior.xy
            if fill: ax.fill(x, y, color=color, alpha=alpha)
            else: ax.plot(x, y, color=color, alpha=alpha, linewidth=linewidth)

def generate_raycast_debug_jpeg(filepath, bms_polys, fs_polys, common_indices, bms_pts, scaled_fs_pts, axis, title_info):
    if not MATPLOTLIB_AVAILABLE: return
    
    fig, ax = plt.subplots(figsize=(10, 10))
    
    for p in bms_polys:
        plot_geom(ax, p, 'blue', alpha=0.1, fill=True)
    for p in fs_polys:
        plot_geom(ax, p, 'red', alpha=0.1, fill=True)
        
    bms_x_list, bms_y_list = [], []
    fs_x_list, fs_y_list = [], []
    
    for idx in common_indices:
        bms_hit, bms_cross = bms_pts[idx]
        fs_hit, fs_cross = scaled_fs_pts[idx]
        
        if axis == 'x':
            bms_x_list.append(bms_hit); bms_y_list.append(bms_cross)
            fs_x_list.append(fs_hit); fs_y_list.append(fs_cross)
            ax.plot([bms_hit, fs_hit], [bms_cross, fs_cross], color='red', linewidth=1.5, alpha=0.6)
        else:
            bms_x_list.append(bms_cross); bms_y_list.append(bms_hit)
            fs_x_list.append(fs_cross); fs_y_list.append(fs_hit)
            ax.plot([bms_cross, fs_cross], [bms_hit, fs_hit], color='red', linewidth=1.5, alpha=0.6)

    ax.scatter(bms_x_list, bms_y_list, color='blue', s=10, label='Valid BMS Perimeter', zorder=5)
    ax.scatter(fs_x_list, fs_y_list, color='orange', s=10, label='Scaled FS Perimeter', zorder=6)
    
    ax.plot([], [], color='red', linewidth=1.5, label='Error Distance (Minimize)')
    
    ax.set_aspect('equal', 'datalim')
    ax.set_title(title_info, fontsize=12, fontweight='bold', pad=15)
    ax.legend(loc='upper right')
    ax.invert_yaxis()
    plt.savefig(filepath, format='jpeg', dpi=100, bbox_inches='tight')
    plt.close(fig)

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

def align_floor_plans(fs_rooms, bms_rooms, debug_dir=None, identifier=None, manual_transform=None):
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
        return fs_mirrored, get_bounds(bms_rooms), fs_mirrored, manual_transform, 0

    if manual_transform:
        print(f"    ⚡ Manual alignment file detected. Skipping automatic alignment.")
        aligned_fs = apply_manual_transform(fs_mirrored, manual_transform)
        return aligned_fs, get_bounds(bms_polys), fs_mirrored, manual_transform, manual_transform.get('rotate', 0)

    # ---------------------------------------------------------
    # PHASE 1: Determine Baseline Orientation and Translation
    # ---------------------------------------------------------
    bms_bounds = get_bounds(bms_polys)
    bms_centroid = ((bms_bounds[0] + bms_bounds[1])/2.0, (bms_bounds[2] + bms_bounds[3])/2.0)
    bms_w = max(bms_bounds[1] - bms_bounds[0], 0.1)
    bms_h = max(bms_bounds[3] - bms_bounds[2], 0.1)
    bms_aspect = bms_w / bms_h

    results = []
    debug_log = [f"Debug Summary for {identifier}", "="*40]
    
    for cardinal_rot in [0, 90, 180, 270]:
        rotated_fs = {k: rotate(p, cardinal_rot, origin=fs_centroid) for k, p in fs_mirrored.items()}
        fs_min_x, fs_max_x, fs_min_y, fs_max_y = get_bounds(rotated_fs)
        fs_w = max(fs_max_x - fs_min_x, 0.1)
        fs_h = max(fs_max_y - fs_min_y, 0.1)

        fs_aspect = fs_w / fs_h
        aspect_sim = min(fs_aspect, bms_aspect) / max(fs_aspect, bms_aspect)
        
        results.append({
            'rot': cardinal_rot,
            'aspect_sim': aspect_sim,
            'rotated_fs': rotated_fs,
            'fs_w': fs_w,
            'fs_h': fs_h
        })

    best_aspect_sim = max(r['aspect_sim'] for r in results)
    top_contenders = [r for r in results if r['aspect_sim'] >= (best_aspect_sim - 0.01)]
    
    for contender in top_contenders:
        scale_x = bms_w / contender['fs_w']
        scale_y = bms_h / contender['fs_h']
        
        temp_scaled_fs_dict = {k: scale(p, xfact=scale_x, yfact=scale_y, origin=(0,0)) for k, p in contender['rotated_fs'].items()}
        
        sfs_min_x, sfs_max_x, sfs_min_y, sfs_max_y = get_bounds(temp_scaled_fs_dict)
        sfs_cx, sfs_cy = (sfs_min_x + sfs_max_x) / 2.0, (sfs_min_y + sfs_max_y) / 2.0
        t_x, t_y = bms_centroid[0] - sfs_cx, bms_centroid[1] - sfs_cy
        
        temp_aligned_fs = {k: translate(p, xoff=t_x, yoff=t_y) for k, p in temp_scaled_fs_dict.items()}
        score = calculate_rotation_score(list(temp_aligned_fs.values()), bms_polys, max(bms_w, bms_h))
        
        contender['alignment_score'] = score
        contender['baseline_fs'] = temp_aligned_fs
        
        debug_log.append(f"Rot {contender['rot']:03d}° | Aspect Match: {contender['aspect_sim']*100:05.1f}% | Wall Alignment Score: {score*100:05.1f}%")

    winning_rotation = max(top_contenders, key=lambda c: c.get('alignment_score', 0))
    best_rot = winning_rotation['rot']
    baseline_fs = winning_rotation['baseline_fs']
    
    debug_log.append(f"\n✅ Base Alignment Chose Rotation {best_rot}°")
    debug_log.append(f"--- 4-Pass Directional Scale Optimization ---")

    # ---------------------------------------------------------
    # PHASE 2: Perimeter Distance Minimization
    # ---------------------------------------------------------
    if debug_dir: print(f"    Starting Perimeter Distance Minimization (Saving frames...)")
    else: print(f"    Starting Perimeter Distance Minimization...")
    current_fs = baseline_fs
    grid_search_excel_data = [] 
    
    frame_dir = None
    if debug_dir and identifier:
        frame_dir = os.path.join(debug_dir, f"{identifier}_frames")
        os.makedirs(frame_dir, exist_ok=True)
    
    steps = [
        ('x', 'min', 'Right', 'Left'),
        ('x', 'max', 'Left', 'Right'),
        ('y', 'min', 'Bottom', 'Top'),
        ('y', 'max', 'Top', 'Bottom')
    ]
    
    bms_union = unary_union(bms_polys)
    
    step_num = 1
    for axis, lock_side, scale_dir, lock_name in steps:
        print(f"    Step {step_num}: Lock {lock_name} Edge -> Scale {scale_dir}...")
        
        min_x, max_x, min_y, max_y = get_bounds(current_fs)
        
        if axis == 'x':
            origin_x = min_x if lock_side == 'min' else max_x
            origin_y = 0 
            origin_coord = origin_x
        else:
            origin_x = 0
            origin_y = min_y if lock_side == 'min' else max_y
            origin_coord = origin_y
            
        sfs_origin = (origin_x, origin_y)
        
        fs_union = unary_union(list(current_fs.values()))
        fs_pts_base = get_raycast_points(fs_union, scale_dir, (min_x, max_x, min_y, max_y))
        
        bms_bbox = get_bounds(bms_polys)
        bms_pts_base = get_raycast_points(bms_union, scale_dir, bms_bbox)
        
        bms_max_dim = max(bms_bbox[1] - bms_bbox[0], bms_bbox[3] - bms_bbox[2])
        bms_pts_base = filter_bms_perimeter_to_bbox(bms_pts_base, scale_dir, bms_bbox, bms_max_dim, tolerance_pct=0.03)
        
        fs_pts_trimmed = trim_raycast_points(fs_pts_base, crop_percent=0.05)
        bms_pts_trimmed = trim_raycast_points(bms_pts_base, crop_percent=0.05)
        
        common_indices = sorted(list(set(fs_pts_trimmed.keys()).intersection(set(bms_pts_trimmed.keys()))))
        
        if not common_indices:
            print(f"      ⚠️ No overlapping bounding-box rays found. Skipping direction.")
            step_num += 1
            continue

        def eval_scale(f, save_img_path=None, step_title=""):
            total_dist = 0.0
            scaled_fs_pts_for_plot = {}
            
            for idx in common_indices:
                fs_hit, cross = fs_pts_trimmed[idx]
                bms_hit, _ = bms_pts_trimmed[idx]
                
                scaled_fs_hit = origin_coord + f * (fs_hit - origin_coord)
                dist = abs(bms_hit - scaled_fs_hit)
                total_dist += dist
                scaled_fs_pts_for_plot[idx] = (scaled_fs_hit, cross)

            avg_dist = total_dist / len(common_indices)
            
            if save_img_path and MATPLOTLIB_AVAILABLE and debug_dir:
                try:
                    xfact = f if axis == 'x' else 1.0
                    yfact = f if axis == 'y' else 1.0
                    scaled_fs_polys = [scale(p, xfact=xfact, yfact=yfact, origin=sfs_origin) for p in current_fs.values()]
                    
                    title = f"{step_title}\nTotal Error: {total_dist:.1f} units | Avg Error: {avg_dist:.2f} units/ray"
                    generate_raycast_debug_jpeg(save_img_path, bms_polys, scaled_fs_polys, common_indices, bms_pts_trimmed, scaled_fs_pts_for_plot, axis, title)
                except Exception:
                    plt.close('all')

            return total_dist, avg_dist

        best_c_error, best_c_f = float('inf'), 1.0
        for f in [round(x * 0.01, 2) for x in range(90, 111)]:
            img_path = os.path.join(frame_dir, f"Step{step_num}_{scale_dir}_Coarse_{f:.2f}x.jpg") if frame_dir else None
            tot_err, avg_err = eval_scale(f, img_path, f"Step {step_num} ({scale_dir}) Coarse: {f:.2f}x")
            
            grid_search_excel_data.append([step_num, scale_dir, 'Coarse', f, tot_err, avg_err, len(common_indices)])
            if tot_err < best_c_error: 
                best_c_error, best_c_f = tot_err, f
        
        best_f_error, best_f_f = float('inf'), 1.0
        for f in [round(best_c_f + (x * 0.001), 3) for x in range(-10, 11)]:
            img_path = os.path.join(frame_dir, f"Step{step_num}_{scale_dir}_Fine_{f:.3f}x.jpg") if frame_dir else None
            tot_err, avg_err = eval_scale(f, img_path, f"Step {step_num} ({scale_dir}) Fine: {f:.3f}x")
            
            grid_search_excel_data.append([step_num, scale_dir, 'Fine', f, tot_err, avg_err, len(common_indices)])
            if tot_err < best_f_error: 
                best_f_error, best_f_f = tot_err, f
        
        xfact = best_f_f if axis == 'x' else 1.0
        yfact = best_f_f if axis == 'y' else 1.0
        current_fs = {k: scale(p, xfact=xfact, yfact=yfact, origin=sfs_origin) for k, p in current_fs.items()}
        
        log_entry = f"Step {step_num} ({scale_dir}): Evaluated Rays={len(common_indices)} | Opt Scale={best_f_f:.3f} | Total Error={best_f_error:.1f}"
        debug_log.append(log_entry)
        step_num += 1

    if debug_dir and identifier:
        with open(os.path.join(debug_dir, f"{identifier}_summary.txt"), 'w', encoding='utf-8') as f:
            f.write("\n".join(debug_log))
            
        gs_wb = openpyxl.Workbook()
        gs_ws = gs_wb.active
        gs_ws.title = "Grid Search Matrix"
        gs_ws.append(["Step Number", "Scaling Direction", "Sweep Phase", "Scale Factor", "Total Distance Error", "Average Ray Error", "Raycast Count"])
        for row in grid_search_excel_data:
            gs_ws.append(row)
        gs_wb.save(os.path.join(debug_dir, f"{identifier}_grid_search.xlsx"))

    return current_fs, bms_bounds, fs_mirrored, None, best_rot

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
        
        # We output multiple polygons with the same data-feature-id so JS can highlight all sub-zones together
        elements.append(f'<polygon id="{dom_id}" data-feature-id="{feature_id}" points="{points_str}" class="{class_name}" data-info="{info_json}"></polygon>')
        
    elements.append(f'<text x="{cx}" y="{cy}" fill="{text_color}" data-cx="{cx}" data-cy="{cy}">{label}</text>')
    elements.append("</g>")
    
    return "\n".join(elements)

def build_and_save_html(aligned_fs_polys, bms_bounds, fs_rooms, bms_rooms, fs_mirrored, output_filename, identifier, manual_transform=None, best_rot=0):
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
        init_r = best_rot
        rad = math.radians(init_r)
        cosR = math.cos(rad)
        sinR = math.sin(rad)
        
        rot_min_x = float('inf'); rot_max_x = -float('inf')
        rot_min_y = float('inf'); rot_max_y = -float('inf')
        
        for item in render_fs_rooms.values():
            geom = item['poly']
            if geom.is_empty: continue
            
            geoms_to_check = geom.geoms if geom.geom_type == 'MultiPolygon' else [geom]
            for p in geoms_to_check:
                for px, py in p.exterior.coords:
                    nx = fs_cx + (px - fs_cx) * cosR - (py - fs_cy) * sinR
                    ny = fs_cy + (px - fs_cx) * sinR + (py - fs_cy) * cosR
                    if nx < rot_min_x: rot_min_x = nx
                    if nx > rot_max_x: rot_max_x = nx
                    if ny < rot_min_y: rot_min_y = ny
                    if ny > rot_max_y: rot_max_y = ny
                
        rot_w = rot_max_x - rot_min_x
        rot_h = rot_max_y - rot_min_y
        fin_w = fin_max_x - fin_min_x
        fin_h = fin_max_y - fin_min_y
        
        init_sx = round(fin_w / rot_w, 4) if rot_w != 0 else 1.0
        init_sy = round(fin_h / rot_h, 4) if rot_h != 0 else 1.0
        init_s = 1.0
        
        init_tx = round(fin_min_x - rot_min_x, 3)
        init_ty = round(rot_max_y - fin_max_y, 3) 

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

    html_template = f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <title>{building_prefix} Debugger</title>
        <script src="https://d3js.org/d3.v7.min.js"></script>
        <script src="https://unpkg.com/polygon-clipping@0.15.3/dist/polygon-clipping.umd.js"></script>
        <script src="https://cdn.jsdelivr.net/npm/xlsx@0.18.5/dist/xlsx.full.min.js"></script>
        <script src="all_alignments_data.js"></script>
        <style>
            body {{ margin: 0; padding: 0; overflow: hidden; font-family: sans-serif; background: #f0f0f0; }}
            #top-bar {{ position: absolute; top: 0; left: 0; width: 100%; height: 50px; background: #222; color: white; display: flex; align-items: center; padding: 0 20px; box-sizing: border-box; z-index: 100; }}
            .view-btn {{ padding: 8px 16px; margin-right: 10px; cursor: pointer; border: none; background: #444; color: white; border-radius: 4px; font-size: 14px; font-weight: bold; transition: background 0.2s; }}
            .view-btn.active {{ background: #0066ff; }}
            .view-btn:hover:not(.active) {{ background: #666; }}
            #main-content {{ display: flex; flex-direction: row; width: 100vw; height: calc(100vh - 50px); margin-top: 50px; overflow: hidden; }}
            #sidebar {{ width: 320px; flex-shrink: 0; background: white; padding: 20px; box-sizing: border-box; box-shadow: 2px 0 8px rgba(0,0,0,0.1); z-index: 10; overflow-y: auto; display: flex; flex-direction: column; }}
            #svg-container {{ flex-grow: 1; position: relative; overflow: hidden; background: #e8e8e8; cursor: grab; }}
            #svg-container:active {{ cursor: grabbing; }}
            #sidebar label.legend {{ display: block; margin-bottom: 8px; font-weight: bold; cursor: pointer; }}
            .legend-bms {{ color: blue; }}
            .legend-fs {{ color: red; }}
            .shortcuts {{ font-size: 12px; color: #444; background: #f9f9f9; padding: 8px; border-radius: 4px; border: 1px solid #ddd; margin-top: 15px; }}
            .manual-align {{ margin-top: 15px; border-top: 1px solid #ccc; padding-top: 15px; }}
            .manual-align h4 {{ margin: 0 0 5px 0; font-size: 14px; }}
            .manual-align .desc {{ font-size: 11px; color: #666; margin-bottom: 10px; line-height: 1.4; }}
            .manual-align label.adj-label {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; font-size: 12px; font-weight: normal; cursor: pointer; }}
            .manual-align input[type="number"] {{ width: 80px; padding: 4px; border: 1px solid #ccc; border-radius: 3px; font-family: monospace; }}
            .btn-reset {{ margin-top: 10px; width: 100%; padding: 6px; background: #f0f0f0; color: #333; border: 1px solid #ccc; border-radius: 4px; cursor: pointer; font-size: 12px; transition: 0.2s; }}
            .btn-reset:hover {{ background: #e0e0e0; }}
            #table-container {{ display: none; width: 100vw; height: calc(100vh - 50px); margin-top: 50px; overflow-y: auto; background: #f9f9f9; box-sizing: border-box; padding-bottom: 50px; }}
            .data-table {{ width: 100%; max-width: 1200px; margin: 30px auto; border-collapse: collapse; background: #fff; box-shadow: 0 2px 8px rgba(0,0,0,0.1); font-family: monospace; font-size: 14px; }}
            .data-table th, .data-table td {{ padding: 12px 15px; text-align: left; border-bottom: 1px solid #ddd; }}
            .data-table th {{ background: #eee; position: sticky; top: 0; z-index: 10; font-family: sans-serif; text-transform: uppercase; letter-spacing: 0.5px; font-size: 13px; box-shadow: 0 1px 2px rgba(0,0,0,0.1); }}
            .data-table tr:hover {{ background: #f1f1f1; }}
            .data-table a {{ color: #0066ff; text-decoration: none; font-weight: bold; }}
            .data-table a:hover {{ text-decoration: underline; }}
            #popup {{ position: fixed; display: none; background: white; padding: 15px; border-radius: 6px; box-shadow: 0 8px 16px rgba(0,0,0,0.3); z-index: 50; min-width: 250px; font-size: 14px; border: 1px solid #ccc; pointer-events: auto; }}
            #popup table {{ width: 100%; border-collapse: collapse; margin-bottom: 15px; }}
            #popup td {{ padding: 6px; border-bottom: 1px solid #eee; }}
            #popup td:first-child {{ font-weight: bold; color: #555; white-space: nowrap; padding-right: 15px; }}
            
            /* MAP FIX: Allow background panning and prevent child elements from blocking drags */
            svg {{ width: 100%; height: 100%; display: block; pointer-events: all; }}
            text {{ pointer-events: none; font-size: 5px; font-weight: bold; text-anchor: middle; dominant-baseline: central; }}
            
            .is-panning #zoom-group {{ pointer-events: none !important; }}
            
            .bms-poly {{ fill: rgba(0, 85, 255, 0.3); stroke: blue; stroke-width: 1.0; cursor: pointer; shape-rendering: optimizeSpeed; }}
            .bms-poly:hover {{ fill: rgba(0, 85, 255, 0.6); stroke-width: 2.0; }}
            .fs-poly {{ fill: rgba(255, 0, 0, 0.2); stroke: red; stroke-width: 1.0; cursor: pointer; shape-rendering: optimizeSpeed; }}
            .fs-poly:hover {{ fill: rgba(255, 0, 0, 0.6); stroke-width: 2.0; }}
            .bms-poly.is-selected {{ fill: rgba(0, 85, 255, 0.7) !important; stroke-width: 2.5 !important; stroke: blue !important; }}
            .fs-poly.is-selected {{ fill: rgba(255, 0, 0, 0.7) !important; stroke-width: 2.5 !important; stroke: red !important; }}
        </style>
    </head>
    <body>
        <div id="top-bar">
            <strong style="margin-right: 30px; font-size: 18px; letter-spacing: 1px;">{building_prefix}</strong>
            <button id="btn-map" class="view-btn active" onclick="switchView('map')">Map View</button>
            <button id="btn-table" class="view-btn" onclick="switchView('table')">Table View</button>
            <button id="btn-export-table" class="view-btn" onclick="exportTableXLSX()" style="display: none; background: #28a745; margin-left: auto;">📥 Export Current Mappings</button>
        </div>

        <div id="main-content">
            <div id="sidebar">
                <h3 style="margin-top: 0;">Layer Toggles</h3>
                <label class="legend legend-bms"><input type="checkbox" id="toggle-bms" checked> Show BMS Zones</label>
                <label class="legend legend-fs"><input type="checkbox" id="toggle-fs" checked> Show Floor Scope</label>
                
                <div class="manual-align">
                    <h4>Manual Alignment UI</h4>
                    <div class="desc">
                        Adjust visually, then hit Regenerate to update overlaps.<br><br>
                        <span style="color: limegreen; font-size: 14px;">●</span> Scale Anchor (Dynamic SW Corner)<br>
                        <span style="color: magenta; font-size: 14px;">●</span> Rotate Anchor (Centroid)
                    </div>
                    <label class="adj-label" style="margin-top: 10px;">Translate X: <input type="number" id="adj-x" value="{init_tx}" step="5"></label>
                    <label class="adj-label">Translate Y: <input type="number" id="adj-y" value="{init_ty}" step="5"></label>
                    <label class="adj-label">Scale (Aspect): <input type="number" id="adj-s" value="{init_s}" step="0.01"></label>
                    <label class="adj-label">Scale X: <input type="number" id="adj-sx" value="{init_sx}" step="0.01"></label>
                    <label class="adj-label">Scale Y: <input type="number" id="adj-sy" value="{init_sy}" step="0.01"></label>
                    <label class="adj-label">Rotate (°): <input type="number" id="adj-r" value="{init_r}" step="0.5"></label>
                    <button class="btn-reset" onclick="resetAlignment()">Reset Alignment</button>
                    
                    <button id="btn-regen" class="btn-reset" onclick="regenerateMappings()" style="background: #cce5ff; border-color: #b8daff; color: #004085; font-weight: bold; margin-top: 15px;">🔄 Regenerate Mappings</button>
                    
                    <button id="btn-save" class="btn-reset" onclick="saveAlignment()" style="background: #d4edda; border-color: #c3e6cb; color: #155724; font-weight: bold; margin-top: 15px;">💾 Save Current Alignment</button>
                    
                    <div style="margin-top: 15px; padding-top: 15px; border-top: 1px solid #ccc;">
                        <button class="btn-reset" onclick="downloadXLSX()" style="margin: 0; padding: 6px; font-size: 11px; background: #e2e3e5; color: #383d41; border-color: #d6d8db; font-weight: bold;">📥 Download Updated Alignments</button>
                    </div>
                </div>

                <div class="shortcuts">
                    <b>Interactions:</b><br>
                    🖱️ <b>Drag:</b> Pan Map<br>
                    🖱️ <b>Scroll:</b> Zoom Map<br>
                    🛑 <b>ALT + Click:</b> View FS Info<br>
                    🔷 <b>CTRL + Click:</b> View BMS Info
                </div>
                
                <button class="btn-reset" onclick="resetZoom()" style="margin-top: 15px; font-weight: bold; background: #e0e0e0; border-color: #bbb;">⌂ Reset Map View</button>
            </div>

            <div id="svg-container">
                <svg id="map-svg" viewBox="{viewbox}">
                    <g id="zoom-group">
                        <g id="bms-layer">{"".join(bms_svg_elements)}</g>
                        <g id="fs-layer">{"".join(fs_svg_elements)}</g>
                        <!-- Dynamic Visual Anchor Dots -->
                        <circle id="anchor-dot-sw" r="6" fill="limegreen" stroke="black" stroke-width="1.5" pointer-events="none" />
                        <circle id="anchor-dot-center" r="6" fill="magenta" stroke="black" stroke-width="1.5" pointer-events="none" />
                    </g>
                </svg>
            </div>
        </div>
        
        <div id="popup"></div>

        <div id="table-container">
            <table class="data-table">
                <thead>
                    <tr>
                        <th>Floor Scope Room</th>
                        <th>Mapped BMS Zones</th>
                    </tr>
                </thead>
                <tbody>
                    {"".join(table_rows)}
                </tbody>
            </table>
        </div>

        <script>
            const fsCx = {fs_cx};
            const fsCy = {fs_cy};
            const allFsPts = {fs_all_pts_json};
            const buildingPrefix = "{building_prefix}";
            
            const initialMapping = {mapping_json};
            let currentMapping = initialMapping;

            function exportTableXLSX() {{
                if (typeof XLSX === 'undefined') {{
                    alert("SheetJS library failed to load. Please check your internet connection.");
                    return;
                }}
                
                let rows = [["space_id", "equipment_name", "floor"]];
                
                const parts = buildingPrefix.split(/[-_]/);
                const floorVal = parts.length > 0 ? parts[parts.length - 1] : "";
                
                const idParts = buildingPrefix.split('-');
                const sitePrefix = idParts.length >= 2 ? idParts[0] + "-" + idParts[1] : buildingPrefix;
                
                for (let fsId of Object.keys(currentMapping).sort()) {{
                    let mappedZones = currentMapping[fsId];
                    if (mappedZones.length === 1 && mappedZones[0] === "Not Served") continue;
                    
                    let shortFsId = fsId;
                    if (buildingPrefix && fsId.startsWith(buildingPrefix + "-")) {{
                        shortFsId = fsId.substring(buildingPrefix.length + 1);
                    }}
                    
                    let spaceId = shortFsId;
                    if (!spaceId.startsWith(sitePrefix)) {{
                        spaceId = buildingPrefix + "-" + shortFsId;
                    }}
                    
                    mappedZones.forEach(eq => {{
                        if (eq && eq !== "Not Served") {{
                            rows.push([spaceId, eq, floorVal]);
                        }}
                    }});
                }}
                
                if (rows.length === 1) {{
                    alert("No valid mappings to export.");
                    return;
                }}
                
                const worksheet = XLSX.utils.aoa_to_sheet(rows);
                const workbook = XLSX.utils.book_new();
                XLSX.utils.book_append_sheet(workbook, worksheet, "PLX Export");
                XLSX.writeFile(workbook, buildingPrefix + "_Mappings.xlsx");
            }}

            function saveAlignment() {{
                const tx = document.getElementById('adj-x').value;
                const ty = document.getElementById('adj-y').value;
                const s = document.getElementById('adj-s').value;
                const sx = document.getElementById('adj-sx').value;
                const sy = document.getElementById('adj-sy').value;
                const r = document.getElementById('adj-r').value;

                const alignmentData = {{
                    floor_name: buildingPrefix,
                    translate_x: parseFloat(tx),
                    translate_y: parseFloat(ty),
                    scale_aspect: parseFloat(s),
                    scale_x: parseFloat(sx),
                    scale_y: parseFloat(sy),
                    rotate: parseFloat(r)
                }};

                let saved = JSON.parse(localStorage.getItem('saved_floor_alignments') || '{{}}');
                saved[buildingPrefix] = alignmentData;
                localStorage.setItem('saved_floor_alignments', JSON.stringify(saved));
                
                const btn = document.getElementById('btn-save');
                const oldText = btn.textContent;
                btn.textContent = "✅ Saved!";
                setTimeout(() => {{ btn.textContent = oldText; }}, 1500);
            }}

            function downloadXLSX() {{
                if (typeof XLSX === 'undefined') {{
                    alert("SheetJS library failed to load. Please check your internet connection.");
                    return;
                }}
                
                let finalData = {{}};
                const savedManual = JSON.parse(localStorage.getItem('saved_floor_alignments') || '{{}}');
                
                if (typeof ALL_ALIGNMENTS !== 'undefined') {{
                    finalData = JSON.parse(JSON.stringify(ALL_ALIGNMENTS));
                }} else {{
                    alert("Warning: Base auto-alignments file not found. Exporting only manual alignments.");
                }}
                
                for (const key in savedManual) {{
                    finalData[key] = savedManual[key];
                }}

                const rows = Object.values(finalData);
                
                if (rows.length === 0) {{
                    alert("No saved alignments to download yet!");
                    return;
                }}

                const worksheet = XLSX.utils.json_to_sheet(rows, {{ 
                    header: ["floor_name", "translate_x", "translate_y", "scale_aspect", "scale_x", "scale_y", "rotate"] 
                }});
                
                const workbook = XLSX.utils.book_new();
                XLSX.utils.book_append_sheet(workbook, worksheet, "Alignments");
                
                XLSX.writeFile(workbook, "all_alignments.xlsx");
            }}

            let lastS = {init_s}, lastSx = {init_sx}, lastSy = {init_sy}, lastR = {init_r};
            let autoAdjusting = false;

            function getTransformMetrics(s, sx, sy, r, tx, ty) {{
                const totalSx = s * sx;
                const totalSy = s * sy;
                
                const rad = r * Math.PI / 180;
                const cosR = Math.cos(rad);
                const sinR = Math.sin(rad);

                let rotMinX = Infinity, rotMaxX = -Infinity;
                let rotMinY = Infinity, rotMaxY = -Infinity;

                for (let i = 0; i < allFsPts.length; i++) {{
                    let px = allFsPts[i][0];
                    let py = allFsPts[i][1];
                    let nx = fsCx + (px - fsCx) * cosR - (py - fsCy) * sinR;
                    let ny = fsCy + (px - fsCx) * sinR + (py - fsCy) * cosR;
                    if (nx < rotMinX) rotMinX = nx;
                    if (nx > rotMaxX) rotMaxX = nx;
                    if (ny < rotMinY) rotMinY = ny;
                    if (ny > rotMaxY) rotMaxY = ny;
                }}

                const anchorX = rotMinX; 
                const anchorY = rotMaxY; 
                
                const scaledCx = anchorX + (fsCx - anchorX) * totalSx;
                const scaledCy = anchorY + (fsCy - anchorY) * totalSy;

                let anc_vis_x = anchorX + tx;
                let anc_vis_y = anchorY - ty;

                let c_vis_x = scaledCx + tx;
                let c_vis_y = scaledCy - ty;

                return {{ anc_vis_x, anc_vis_y, c_vis_x, c_vis_y, anchorX, anchorY }};
            }}

            function updateTransform(event) {{
                if (autoAdjusting) return;

                const s = parseFloat(document.getElementById('adj-s').value) || 1;
                const sx = parseFloat(document.getElementById('adj-sx').value) || 1;
                const sy = parseFloat(document.getElementById('adj-sy').value) || 1;
                const r = parseFloat(document.getElementById('adj-r').value) || 0;
                let inputTx = parseFloat(document.getElementById('adj-x').value) || 0;
                let inputTy = parseFloat(document.getElementById('adj-y').value) || 0;

                let tx = inputTx;
                let ty = inputTy;

                if (event && event.target) {{
                    const elId = event.target.id;
                    const oldMetrics = getTransformMetrics(lastS, lastSx, lastSy, lastR, tx, ty);
                    const newMetrics = getTransformMetrics(s, sx, sy, r, tx, ty);

                    let deltaTx = 0;
                    let deltaTy = 0;

                    if (elId === 'adj-s' || elId === 'adj-sx' || elId === 'adj-sy') {{
                        deltaTx = oldMetrics.anc_vis_x - newMetrics.anc_vis_x;
                        deltaTy = -(oldMetrics.anc_vis_y - newMetrics.anc_vis_y);
                    }} else if (elId === 'adj-r') {{
                        deltaTx = oldMetrics.c_vis_x - newMetrics.c_vis_x;
                        deltaTy = -(oldMetrics.c_vis_y - newMetrics.c_vis_y);
                    }}

                    if (Math.abs(deltaTx) > 0.001 || Math.abs(deltaTy) > 0.001) {{
                        tx += deltaTx;
                        ty += deltaTy;
                        
                        inputTx = tx;
                        inputTy = ty;

                        autoAdjusting = true;
                        document.getElementById('adj-x').value = parseFloat(inputTx.toFixed(3));
                        document.getElementById('adj-y').value = parseFloat(inputTy.toFixed(3));
                        autoAdjusting = false;
                    }}
                }}

                lastS = s;
                lastSx = sx;
                lastSy = sy;
                lastR = r;

                const totalSx = s * sx;
                const totalSy = s * sy;
                
                const metrics = getTransformMetrics(s, sx, sy, r, tx, ty);

                const tTranslate = `translate(${{tx}}, ${{-ty}})`;
                const tScale = `translate(${{metrics.anchorX}}, ${{metrics.anchorY}}) scale(${{totalSx}}, ${{totalSy}}) translate(${{-metrics.anchorX}}, ${{-metrics.anchorY}})`;
                const tRotate = `rotate(${{r}}, ${{fsCx}}, ${{fsCy}})`;

                document.getElementById('fs-layer').setAttribute('transform', `${{tTranslate}} ${{tScale}} ${{tRotate}}`);
                
                const dotSw = document.getElementById('anchor-dot-sw');
                if (dotSw) {{
                    dotSw.setAttribute('cx', metrics.anc_vis_x);
                    dotSw.setAttribute('cy', metrics.anc_vis_y);
                }}
                const dotCenter = document.getElementById('anchor-dot-center');
                if (dotCenter) {{
                    dotCenter.setAttribute('cx', metrics.c_vis_x);
                    dotCenter.setAttribute('cy', metrics.c_vis_y);
                }}
                
                if (totalSx !== 0 && totalSy !== 0) {{
                    const invSx = 1 / totalSx;
                    const invSy = 1 / totalSy;
                    const texts = document.querySelectorAll('#fs-layer text');
                    texts.forEach(t => {{
                        const cx = parseFloat(t.getAttribute('data-cx'));
                        const cy = parseFloat(t.getAttribute('data-cy'));
                        t.setAttribute('transform', `translate(${{cx}}, ${{cy}}) rotate(${{-r}}) scale(${{invSx}}, ${{invSy}}) translate(${{-cx}}, ${{-cy}})`);
                    }});
                }}
            }}

            function resetAlignment() {{
                autoAdjusting = true;
                document.getElementById('adj-x').value = {init_tx};
                document.getElementById('adj-y').value = {init_ty};
                document.getElementById('adj-s').value = {init_s};
                document.getElementById('adj-sx').value = {init_sx};
                document.getElementById('adj-sy').value = {init_sy};
                document.getElementById('adj-r').value = {init_r};
                autoAdjusting = false;
                
                lastS = {init_s}; lastSx = {init_sx}; lastSy = {init_sy}; lastR = {init_r};
                updateTransform();
            }}

            ['adj-x', 'adj-y', 'adj-s', 'adj-sx', 'adj-sy', 'adj-r'].forEach(id => {{
                document.getElementById(id).addEventListener('input', updateTransform);
            }});
            
            updateTransform();

            function getShoelaceArea(ring) {{
                let area = 0;
                for (let i = 0, n = ring.length; i < n - 1; i++) {{
                    area += ring[i][0] * ring[i+1][1] - ring[i+1][0] * ring[i][1];
                }}
                return Math.abs(area / 2);
            }}

            function getPolygonArea(poly) {{
                let totalArea = 0;
                for (let j = 0; j < poly.length; j++) {{
                    let ringArea = getShoelaceArea(poly[j]);
                    if (j === 0) totalArea += ringArea;
                    else totalArea -= ringArea;
                }}
                return totalArea;
            }}

            function getMultipolygonArea(multipoly) {{
                let totalArea = 0;
                for (let i = 0; i < multipoly.length; i++) {{
                    totalArea += getPolygonArea(multipoly[i]);
                }}
                return totalArea;
            }}

            function getBBox(ring) {{
                let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
                for (let i = 0; i < ring.length; i++) {{
                    if (ring[i][0] < minX) minX = ring[i][0];
                    if (ring[i][1] < minY) minY = ring[i][1];
                    if (ring[i][0] > maxX) maxX = ring[i][0];
                    if (ring[i][1] > maxY) maxY = ring[i][1];
                }}
                return {{ minX, minY, maxX, maxY }};
            }}

            function bboxesIntersect(b1, b2) {{
                return !(b2.minX > b1.maxX || b2.maxX < b1.minX || b2.minY > b1.maxY || b2.maxY < b1.minY);
            }}

            function preparePolygon(pts) {{
                const ring = [...pts];
                if (ring.length > 0) {{
                    const first = ring[0];
                    const last = ring[ring.length - 1];
                    if (Math.abs(first[0] - last[0]) > 1e-9 || Math.abs(first[1] - last[1]) > 1e-9) {{
                        ring.push([first[0], first[1]]);
                    }}
                }}
                return [ring];
            }}

            function parsePoints(pointsStr) {{
                return pointsStr.trim().split(/\\s+/).map(p => {{
                    let coords = p.split(',');
                    return [parseFloat(coords[0]), parseFloat(coords[1])];
                }});
            }}

            function regenerateMappings() {{
                if (typeof polygonClipping === 'undefined') {{
                    alert("The polygon-clipping geometry library failed to load from CDN. Check your internet connection.");
                    return;
                }}

                const btn = document.getElementById('btn-regen');
                const oldText = btn.textContent;
                btn.textContent = "⏳ Calculating Overlaps...";
                btn.disabled = true;

                setTimeout(() => {{
                    try {{
                        const fsPolys = document.querySelectorAll('.fs-poly');
                        const bmsPolys = document.querySelectorAll('.bms-poly');

                        const svgNode = document.getElementById('map-svg');
                        const fsLayer = document.getElementById('fs-layer');
                        
                        let ctm = svgNode.createSVGMatrix();
                        if (fsLayer.transform.baseVal.numberOfItems > 0) {{
                            const consolidated = fsLayer.transform.baseVal.consolidate();
                            if (consolidated) ctm = consolidated.matrix;
                        }}

                        const bmsData = Array.from(bmsPolys).map(el => {{
                            let pts = parsePoints(el.getAttribute('points'));
                            let poly = preparePolygon(pts);
                            return {{
                                id: el.getAttribute('data-feature-id'),
                                poly: poly,
                                area: getPolygonArea(poly),
                                bbox: getBBox(poly[0])
                            }};
                        }});

                        const mapping = {{}};

                        fsPolys.forEach(el => {{
                            let fsIdFull = el.getAttribute('data-feature-id');
                            let originalPts = el.getAttribute('points');
                            
                            let coords = parsePoints(originalPts);
                            let transformedPts = coords.map(pt => {{
                                let svgPt = svgNode.createSVGPoint();
                                svgPt.x = pt[0];
                                svgPt.y = pt[1];
                                let tPt = svgPt.matrixTransform(ctm);
                                return [tPt.x, tPt.y];
                            }});

                            let poly = preparePolygon(transformedPts);

                            let fsArea = getPolygonArea(poly);
                            if (fsArea < 0.1) return;
                            
                            let fsBBox = getBBox(poly[0]);
                            let mappedBmsZones = [];

                            bmsData.forEach(bms => {{
                                if (bms.area < 0.1) return;
                                
                                if (!bboxesIntersect(fsBBox, bms.bbox)) return;

                                try {{
                                    let isect = polygonClipping.intersection([poly], [bms.poly]);
                                    let overlapArea = getMultipolygonArea(isect);

                                    if ((overlapArea / fsArea > 0.50) || (overlapArea / bms.area > 0.50)) {{
                                        mappedBmsZones.push(bms.id);
                                    }}
                                }} catch (e) {{
                                    console.warn("Polygon Geometry Intersection failed for", fsIdFull, bms.id, e);
                                }}
                            }});

                            if (mappedBmsZones.length > 0) {{
                                // Deduplicate the IDs in case multiple fragments of a MultiPolygon matched
                                mapping[fsIdFull] = [...new Set(mappedBmsZones)];
                            }} else {{
                                mapping[fsIdFull] = ["Not Served"];
                            }}
                        }});
                        
                        currentMapping = mapping; // Overwrite the JS state with the new mappings
                        updateTableUI(mapping);
                        alert("Mappings regenerated successfully according to your new alignment layout!");
                    }} catch (err) {{
                        console.error(err);
                        alert("An error occurred during regeneration. Check the developer console.");
                    }} finally {{
                        btn.textContent = oldText;
                        btn.disabled = false;
                    }}
                }}, 50);
            }}

            function updateTableUI(mapping) {{
                const tbody = document.querySelector('.data-table tbody');
                tbody.innerHTML = '';

                const fsIds = Object.keys(mapping).sort();
                if (fsIds.length === 0) {{
                     tbody.innerHTML = '<tr><td colspan="2" style="text-align:center; padding: 25px;">No mappings could be established for this alignment.</td></tr>';
                     switchView('table');
                     return;
                }}

                fsIds.forEach(fsId => {{
                    let shortFsId = fsId;
                    if (buildingPrefix && fsId.startsWith(buildingPrefix + "-")) {{
                        shortFsId = fsId.substring(buildingPrefix.length + 1);
                    }}

                    let tr = document.createElement('tr');

                    let td1 = document.createElement('td');
                    let a1 = document.createElement('a');
                    a1.href = "javascript:void(0)";
                    a1.onclick = () => highlightFeature('fs-poly', fsId);
                    a1.textContent = shortFsId;
                    td1.appendChild(a1);

                    let td2 = document.createElement('td');
                    if (mapping[fsId].length === 1 && mapping[fsId][0] === "Not Served") {{
                        td2.textContent = "Not Served";
                    }} else {{
                        let bmsLinks = mapping[fsId].map(bmsId => {{
                            return `<a href="javascript:void(0)" onclick="highlightFeature('bms-poly', '${{bmsId}}')">${{bmsId}}</a>`;
                        }});
                        td2.innerHTML = bmsLinks.join(', ');
                    }}

                    tr.appendChild(td1);
                    tr.appendChild(td2);
                    tbody.appendChild(tr);
                }});
                
                switchView('table');
                
                const tableBtn = document.getElementById('btn-table');
                tableBtn.style.transition = 'background 0.3s';
                tableBtn.style.backgroundColor = '#28a745'; 
                setTimeout(() => {{ tableBtn.style.backgroundColor = ''; }}, 600);
            }}

            function closePopup() {{
                document.getElementById('popup').style.display = 'none';
                document.querySelectorAll('.is-selected').forEach(el => el.classList.remove('is-selected'));
            }}

            function switchView(view) {{
                closePopup();
                if (view === 'map') {{
                    document.getElementById('main-content').style.display = 'flex';
                    document.getElementById('table-container').style.display = 'none';
                    document.getElementById('btn-map').classList.add('active');
                    document.getElementById('btn-table').classList.remove('active');
                    document.getElementById('btn-export-table').style.display = 'none';
                }} else {{
                    document.getElementById('main-content').style.display = 'none';
                    document.getElementById('table-container').style.display = 'block';
                    document.getElementById('btn-map').classList.remove('active');
                    document.getElementById('btn-table').classList.add('active');
                    document.getElementById('btn-export-table').style.display = 'inline-block';
                }}
            }}

            const svg = d3.select("#map-svg");
            const zoomGroup = d3.select("#zoom-group");
            const popup = document.getElementById('popup');
            
            const zoom = d3.zoom()
                .scaleExtent([0.1, 30])
                .on("start", () => {{ d3.select("#svg-container").classed("is-panning", true); }})
                .on("zoom", (event) => {{ zoomGroup.attr("transform", event.transform); }})
                .on("end", () => {{ d3.select("#svg-container").classed("is-panning", false); }});
            svg.call(zoom);

            function resetZoom() {{
                svg.transition().duration(750).call(zoom.transform, d3.zoomIdentity);
                closePopup();
            }}

            document.getElementById('toggle-bms').addEventListener('change', function() {{
                document.getElementById('bms-layer').style.display = this.checked ? 'inline' : 'none';
                closePopup();
            }});
            document.getElementById('toggle-fs').addEventListener('change', function() {{
                document.getElementById('fs-layer').style.display = this.checked ? 'inline' : 'none';
                closePopup();
            }});

            function renderPopupHTML(info) {{
                let content = `<h3 style="margin-top: 0; color: ${{info.Layer === 'BMS HVAC' ? 'blue' : 'red'}}">${{info.Layer}} Detail</h3>`;
                content += '<table>';
                for (const [key, val] of Object.entries(info)) {{
                    if (key !== 'Layer' && !key.startsWith('_')) {{
                        content += `<tr><td>${{key}}</td><td>${{val}}</td></tr>`;
                    }}
                }}
                content += '</table><button onclick="closePopup()" style="width: 100%; padding: 6px; cursor: pointer;">Close</button>';
                return content;
            }}

            function positionPopup(targetElement, event = null) {{
                const popupRect = popup.getBoundingClientRect();
                let left, top;

                if (event) {{
                    left = event.clientX + 15;
                    top = event.clientY + 15;
                }} else {{
                    const targetRect = targetElement.getBoundingClientRect();
                    left = targetRect.right + 15;
                    top = targetRect.top + (targetRect.height / 2) - (popupRect.height / 2);
                }}

                if (left + popupRect.width > window.innerWidth) left = window.innerWidth - popupRect.width - 25;
                if (left < 335) left = 335; 
                if (top + popupRect.height > window.innerHeight) top = window.innerHeight - popupRect.height - 25;
                if (top < 65) top = 65; 

                popup.style.left = left + 'px';
                popup.style.top = top + 'px';
            }}

            function highlightFeature(polyClass, featureId) {{
                switchView('map');
                
                if (polyClass === 'fs-poly' && !document.getElementById('toggle-fs').checked) {{
                    document.getElementById('toggle-fs').click();
                }}
                if (polyClass === 'bms-poly' && !document.getElementById('toggle-bms').checked) {{
                    document.getElementById('toggle-bms').click();
                }}

                const targets = document.querySelectorAll(`.${{polyClass}}[data-feature-id="${{featureId}}"]`);
                if (targets.length === 0) return;

                closePopup();
                
                let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;

                targets.forEach(target => {{
                    target.classList.add('is-selected');

                    const gNode = target.parentNode;
                    gNode.parentNode.appendChild(gNode);

                    if (polyClass === 'bms-poly') {{
                        const layer = document.getElementById('bms-layer');
                        layer.parentNode.appendChild(layer);
                    }} else {{
                        const layer = document.getElementById('fs-layer');
                        layer.parentNode.appendChild(layer);
                    }}
                    
                    const bbox = target.getBBox();
                    if (bbox.x < minX) minX = bbox.x;
                    if (bbox.y < minY) minY = bbox.y;
                    if (bbox.x + bbox.width > maxX) maxX = bbox.x + bbox.width;
                    if (bbox.y + bbox.height > maxY) maxY = bbox.y + bbox.height;
                }});

                const firstTarget = targets[0];
                const info = JSON.parse(firstTarget.getAttribute('data-info'));
                
                const svgNode = document.getElementById('map-svg');
                const viewBox = svgNode.viewBox.baseVal;
                
                let cx = minX + (maxX - minX) / 2;
                let cy = minY + (maxY - minY) / 2;
                let w = maxX - minX;
                let h = maxY - minY;
                
                if (polyClass === 'fs-poly') {{
                    const fsLayer = document.getElementById('fs-layer');
                    let ctm = svgNode.createSVGMatrix();
                    if (fsLayer.transform.baseVal.numberOfItems > 0) {{
                        const consolidated = fsLayer.transform.baseVal.consolidate();
                        if (consolidated) ctm = consolidated.matrix;
                    }}
                    
                    let svgPt = svgNode.createSVGPoint();
                    svgPt.x = cx;
                    svgPt.y = cy;
                    let tPt = svgPt.matrixTransform(ctm);
                    cx = tPt.x;
                    cy = tPt.y;
                    
                    // Roughly scale the width/height by the transform scale so the zoom bounds fit correctly
                    w *= ctm.a; 
                    h *= ctm.d;
                }}
                
                const scaleX = viewBox.width / (w || 100);
                const scaleY = viewBox.height / (h || 100);
                let targetScale = Math.min(scaleX, scaleY) * 0.8; 
                targetScale = Math.min(Math.max(targetScale, 1.5), 15);
                
                const zoomTx = viewBox.x + viewBox.width / 2 - cx * targetScale;
                const zoomTy = viewBox.y + viewBox.height / 2 - cy * targetScale;
                
                d3.select("#map-svg").transition().duration(850).call(zoom.transform, d3.zoomIdentity.translate(zoomTx, zoomTy).scale(targetScale))
                    .on("end", () => {{
                        popup.innerHTML = renderPopupHTML(info);
                        popup.style.display = 'block';
                        positionPopup(firstTarget);
                    }});
            }}

            d3.select("#svg-container").on("click", (event) => {{
                if (event.defaultPrevented) return;
                closePopup(); 

                const elements = document.elementsFromPoint(event.clientX, event.clientY);
                let clickedTarget = null;

                if (event.ctrlKey) {{
                    clickedTarget = elements.find(el => el.classList.contains('bms-poly'));
                }} else if (event.altKey) {{
                    clickedTarget = elements.find(el => el.classList.contains('fs-poly'));
                }} else {{
                    clickedTarget = elements.find(el => el.classList.contains('fs-poly') || el.classList.contains('bms-poly'));
                }}

                if (clickedTarget) {{
                    const featureId = clickedTarget.getAttribute('data-feature-id');
                    const polyClass = clickedTarget.classList.contains('bms-poly') ? 'bms-poly' : 'fs-poly';
                    
                    const targets = document.querySelectorAll(`.${{polyClass}}[data-feature-id="${{featureId}}"]`);
                    
                    targets.forEach(target => {{
                        target.classList.add('is-selected');

                        const gNode = target.parentNode;
                        gNode.parentNode.appendChild(gNode);

                        if (polyClass === 'bms-poly') {{
                            const bmsLayer = document.getElementById('bms-layer');
                            bmsLayer.parentNode.appendChild(bmsLayer);
                        }} else if (polyClass === 'fs-poly') {{
                            const fsLayer = document.getElementById('fs-layer');
                            fsLayer.parentNode.appendChild(fsLayer);
                        }}
                    }});

                    const info = JSON.parse(clickedTarget.getAttribute('data-info'));
                    popup.innerHTML = renderPopupHTML(info);
                    popup.style.display = 'block';
                    positionPopup(clickedTarget, event);
                }}
            }});
        </script>
    </body>
    </html>
    """

    with open(output_filename, 'w', encoding='utf-8') as f:
        f.write(html_template)
        
    return export_mapping, transform_data

def generate_interactive_html(fs_svg, bms_svg, output_filename="interactive_map.html", debug_dir=None, identifier=None, gap_threshold=5.0, manual_transform=None):
    fs_rooms = extract_fs_rooms(fs_svg)
    bms_rooms = extract_bms_rooms(bms_svg)
    
    if manual_transform:
        print(f"    ⚡ Manual alignment detected for {identifier}. Skipping BMS gap closure.")
    else:
        bms_rooms = close_bms_gaps(bms_rooms, gap_threshold)
    
    aligned_polys, bms_bounds, fs_mirrored, man_trans, best_rot = align_floor_plans(fs_rooms, bms_rooms, debug_dir, identifier, manual_transform)
    
    export_mapping, transform_data = build_and_save_html(aligned_polys, bms_bounds, fs_rooms, bms_rooms, fs_mirrored, output_filename, identifier, man_trans, best_rot)
    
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

def process_directories(fs_dir, bms_dir, output_dir, test_identifiers=None, gap_threshold=5.0, debug_mode=False, manual_alignments_path=None, manual_mappings_path=None):
    if not os.path.exists(fs_dir):
        print(f"❌ Error: Floor Scope directory not found at '{fs_dir}'")
        return
    if not os.path.exists(bms_dir):
        print(f"❌ Error: BMS directory not found at '{bms_dir}'")
        return

    os.makedirs(output_dir, exist_ok=True)
    
    debug_dir = None
    if debug_mode:
        debug_dir = os.path.join(output_dir, "debug")
        os.makedirs(debug_dir, exist_ok=True)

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
                debug_dir=debug_dir,
                identifier=identifier,
                gap_threshold=gap_threshold,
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

    # Merge this run's calculations (both baked pre-alignments and fresh auto-guesses) 
    # into the historical data loaded from your root .xlsx file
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
        
    if debug_mode:
        print(f"🔍 Debug files saved to: {debug_dir}")
    else:
        print(f"🔍 Debug files: Skipped (--debug false)")
        
    print(f"🎚️  BMS Gap Threshold Used: {gap_threshold}")
    print("="*50)

def str2bool(v):
    if isinstance(v, bool): return v
    if v.lower() in ('yes', 'true', 't', 'y', '1'): return True
    elif v.lower() in ('no', 'false', 'f', 'n', '0'): return False
    else: raise argparse.ArgumentTypeError('Boolean value expected.')

if __name__ == "__main__":
    import shutil
    
    parser = argparse.ArgumentParser(description="Unify Floorscope and BMS floor plans.")
    parser.add_argument('--test', nargs='+', help="List of identifiers to process (comma or space separated)")
    parser.add_argument('--gap_threshold', type=float, default=5.0, help="Max gap size between BMS double-lines to merge into a single line (default: 5.0)")
    parser.add_argument('--debug', type=str2bool, default=False, help="Run with debug outputs enabled (default: false)")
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
        args.gap_threshold, 
        args.debug, 
        active_alignments_path,
        args.manual_mappings
    )