import pandas as pd
import re
import argparse
import os

def convert_floor_name(row_name):
    """Applies the BMS conversion logic to a raw filename."""
    if pd.isna(row_name):
        return row_name
        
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
    
    row_str = str(row_name)
    has_svg = row_str.lower().endswith('.svg')
    base_name = row_str[:-4] if has_svg else row_str
    
    converted = None
    for pattern, num_str in floor_patterns:
        match = re.search(pattern, base_name.lower())
        if match:
            # Split by hyphen to isolate the building code from the floor string
            parts = base_name.split('-')
            
            match_part_idx = -1
            for i, part in enumerate(parts):
                if re.search(pattern, part.lower()):
                    match_part_idx = i
                    break
            
            # Rebuild the string using the building code + the standardized floor mapped number
            if match_part_idx > 0:
                building_code = "-".join(parts[:match_part_idx])
            else:
                # Fallback if no hyphen separated the string
                building_code = base_name[:match.start()].rstrip('-_')
                
            converted = f"{building_code}-{num_str}"
            break
            
    if not converted:
        converted = base_name
        
    if has_svg:
        converted += ".svg"
        
    return converted

def main():
    parser = argparse.ArgumentParser(description="Convert BMS raw floor names to standardized names.")
    
    # Calculate absolute paths relative to this script's location
    script_dir = os.path.dirname(os.path.abspath(__file__))
    default_excel_path = os.path.abspath(os.path.join(script_dir, "..", "bms_svgs", "floor_list.xlsx"))
    
    parser.add_argument("--input", type=str, default=default_excel_path,
                        help="Path to the input floor_list.xlsx file.")
    parser.add_argument("--output", type=str, default=default_excel_path,
                        help="Path to save the updated Excel file (defaults to overwriting input).")
    
    args = parser.parse_args()
    
    if not os.path.exists(args.input):
        print(f"Error: Could not find input file at {args.input}")
        return
        
    print(f"Loading {args.input}...")
    try:
        df = pd.read_excel(args.input)
    except Exception as e:
        print(f"Error loading Excel file: {e}")
        return
    
    if 'floor_name' not in df.columns:
        print("Error: The Excel file must contain a 'floor_name' column.")
        return
        
    print("Applying naming conversion logic...")
    df['converted_name'] = df['floor_name'].apply(convert_floor_name)
    
    # Reorder columns to place 'converted_name' immediately after 'floor_name'
    cols = df.columns.tolist()
    cols.insert(cols.index('floor_name') + 1, cols.pop(cols.index('converted_name')))
    df = df[cols]
    
    print(f"Saving updated list to {args.output}...")
    df.to_excel(args.output, index=False)
    print("Done! The floor list has been successfully updated.")

if __name__ == "__main__":
    main()