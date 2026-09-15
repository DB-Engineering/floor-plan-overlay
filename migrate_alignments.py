import os
import math
import openpyxl
from shapely.geometry import Point
from shapely.affinity import translate, rotate, scale
import unify_floorplans

print("🚀 Starting Alignment Migration (Strict Affine Inversion)...")

root_dir = os.path.dirname(os.path.abspath(__file__))
fs_dir = os.path.join(root_dir, "floorscope_svgs")
bms_dir = os.path.join(root_dir, "bms_svgs")

old_xlsx = os.path.join(root_dir, "all_alignments.xlsx")
new_xlsx = os.path.join(root_dir, "all_alignments_v2.xlsx")

alignments = unify_floorplans.load_manual_alignments(old_xlsx)

fs_files = [f for f in os.listdir(fs_dir) if f.lower().endswith('.svg')]
bms_files = [f for f in os.listdir(bms_dir) if f.lower().endswith('.svg')]

fs_dict = {f.replace('floorscope_', '').replace('.svg', ''): f for f in fs_files}
bms_dict = {f.replace('bms_', '').replace('.svg', ''): f for f in bms_files}

migrated_data = []

for bms_id, data in alignments.items():
    data['floor_name'] = bms_id  # Safety fallback to prevent KeyErrors on skips
    
    fs_id = bms_id
    if fs_id not in fs_dict or bms_id not in bms_dict:
        print(f"⚠️ Skipping {bms_id}: Could not find both SVGs to map bounding boxes.")
        migrated_data.append(data)
        continue

    with open(os.path.join(fs_dir, fs_dict[fs_id]), 'r', encoding='utf-8') as f:
        fs_rooms = unify_floorplans.extract_fs_rooms(f.read())
    with open(os.path.join(bms_dir, bms_dict[bms_id]), 'r', encoding='utf-8') as f:
        bms_rooms = unify_floorplans.extract_bms_rooms(f.read())

    # --- 1. Map Original FS State ---
    fs_bounds = unify_floorplans.get_bounds(fs_rooms)
    fs_centroid_base = Point((fs_bounds[0] + fs_bounds[1])/2.0, (fs_bounds[2] + fs_bounds[3])/2.0)
    
    # Generate the mirrored FS (This was the starting state for the old UI)
    fs_mirrored = {k: scale(v['poly'], 1.0, -1.0, origin=fs_centroid_base) for k, v in fs_rooms.items()}
    fs_mirrored_bounds = unify_floorplans.get_bounds(fs_mirrored)
    fs_centroid = Point((fs_mirrored_bounds[0] + fs_mirrored_bounds[1])/2.0, (fs_mirrored_bounds[2] + fs_mirrored_bounds[3])/2.0)

    # --- 2. Map Original BMS State ---
    bms_bounds = unify_floorplans.get_bounds(bms_rooms)
    bms_centroid = Point((bms_bounds[0] + bms_bounds[1])/2.0, (bms_bounds[2] + bms_bounds[3])/2.0)

    # --- 3. Extract Old UI Parameters ---
    tx = data.get('translate_x', 0)
    ty = data.get('translate_y', 0)
    sx = data.get('scale_x', 1) * data.get('scale_aspect', 1)
    sy = data.get('scale_y', 1) * data.get('scale_aspect', 1)
    r = data.get('rotate', 0)

    # --- 4. Find Old FS Scale Anchor ---
    rad = math.radians(r)
    cosR, sinR = math.cos(rad), math.sin(rad)
    rotMinX = float('inf'); rotMaxX = -float('inf')
    rotMinY = float('inf'); rotMaxY = -float('inf')

    for geom in fs_mirrored.values():
        if geom.is_empty: continue
        geoms_to_check = geom.geoms if geom.geom_type == 'MultiPolygon' else [geom]
        for p in geoms_to_check:
            for px, py in p.exterior.coords:
                nx = fs_centroid.x + (px - fs_centroid.x) * cosR - (py - fs_centroid.y) * sinR
                ny = fs_centroid.y + (px - fs_centroid.x) * sinR + (py - fs_centroid.y) * cosR
                if nx < rotMinX: rotMinX = nx
                if nx > rotMaxX: rotMaxX = nx
                if ny < rotMinY: rotMinY = ny
                if ny > rotMaxY: rotMaxY = ny
                
    fs_anchor = Point(rotMinX, rotMaxY)

    # --- 5. Determine New UI Parameters ---
    new_r = -r
    new_sx = 1.0 / sx if sx != 0 else 1.0
    new_sy = 1.0 / sy if sy != 0 else 1.0

    # --- 6. Find New BMS Scale Anchor ---
    rad_new = math.radians(new_r)
    cosRn, sinRn = math.cos(rad_new), math.sin(rad_new)
    rotMinXn = float('inf'); rotMaxXn = -float('inf')
    rotMinYn = float('inf'); rotMaxYn = -float('inf')

    for item in bms_rooms.values():
        geom = item['poly']
        if geom.is_empty: continue
        geoms_to_check = geom.geoms if geom.geom_type == 'MultiPolygon' else [geom]
        for p in geoms_to_check:
            for px, py in p.exterior.coords:
                nx = bms_centroid.x + (px - bms_centroid.x) * cosRn - (py - bms_centroid.y) * sinRn
                ny = bms_centroid.y + (px - bms_centroid.x) * sinRn + (py - bms_centroid.y) * cosRn
                if nx < rotMinXn: rotMinXn = nx
                if nx > rotMaxXn: rotMaxXn = nx
                if ny < rotMinYn: rotMinYn = ny
                if ny > rotMaxYn: rotMaxYn = ny
                
    bms_anchor = Point(rotMinXn, rotMaxYn)

    # --- 7. Strict Matrix Inversion to Find Perfect Translation ---
    # To find exactly where the BMS needs to move, we take a single point (bms_centroid).
    # We figure out where that point *should* end up by perfectly reversing the old FS transformations.
    # T_old_inv(P) = Rotate(-r)[Scale(1/sx, 1/sy)[Translate(-tx, +ty)[P]]]
    
    p1 = translate(bms_centroid, xoff=-tx, yoff=ty)
    p2 = scale(p1, xfact=new_sx, yfact=new_sy, origin=fs_anchor)
    p_target = rotate(p2, -r, origin=fs_centroid)

    # Now we apply the NEW Rotation and Scale to that same starting point to see where it naturally lands.
    # M_new_partial(P) = Scale(sx', sy')[Rotate(r')[P]]
    
    p_a = rotate(bms_centroid, new_r, origin=bms_centroid)
    p_temp = scale(p_a, xfact=new_sx, yfact=new_sy, origin=bms_anchor)

    # The difference between where it landed (p_temp) and where it NEEDS to be (p_target) 
    # is the exact translation vector our new UI needs.
    new_tx = round(p_target.x - p_temp.x, 3)
    new_ty = round(-(p_target.y - p_temp.y), 3)

    migrated_data.append({
        'floor_name': bms_id,
        'translate_x': new_tx,
        'translate_y': new_ty,
        'scale_aspect': 1.0,
        'scale_x': round(new_sx, 5),
        'scale_y': round(new_sy, 5),
        'rotate': new_r
    })
    print(f"✅ Inverted {bms_id} | Old T: ({tx}, {ty}) -> New T: ({new_tx}, {new_ty})")

wb = openpyxl.Workbook()
ws = wb.active
ws.title = "Alignments"
ws.append(["floor_name", "translate_x", "translate_y", "scale_aspect", "scale_x", "scale_y", "rotate"])

for data in migrated_data:
    ws.append([data['floor_name'], data['translate_x'], data['translate_y'], data['scale_aspect'], data['scale_x'], data['scale_y'], data['rotate']])

wb.save(new_xlsx)
print(f"🎉 Complete! Saved {len(migrated_data)} migrated alignments to {new_xlsx}")