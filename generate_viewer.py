import os
import json
import argparse

# Your output directory
out_dir = "/usr/local/google/home/aadalen/Documents/floor-plan-overlay/interactive_floor_plans"

def create_viewer(manual_mappings_path=None):
    if not os.path.exists(out_dir):
        print(f"❌ Directory not found: {out_dir}")
        return

    # Grab all HTML files except the viewer itself
    all_html_files = sorted([f for f in os.listdir(out_dir) if f.endswith('.html') and f != 'viewer.html'])
    
    # If the user provided a mappings file, filter the files
    if manual_mappings_path:
        if not os.path.exists(manual_mappings_path):
            print(f"❌ Mapping file not found: {manual_mappings_path}")
            return
            
        try:
            import pandas as pd
        except ImportError:
            print("❌ Missing required libraries to read .xlsx files.")
            print("   Please run: pip install pandas openpyxl")
            return
            
        try:
            print(f"📄 Reading mappings from {manual_mappings_path}...")
            df = pd.read_excel(manual_mappings_path)
            
            if 'floor_name' not in df.columns or 'execute_mapping' not in df.columns:
                print("❌ The Excel file must contain 'floor_name' and 'execute_mapping' columns.")
                return
            
            # Find all rows where execute_mapping is "YES" (case-insensitive for safety)
            approved_rows = df[df['execute_mapping'].astype(str).str.strip().str.upper() == 'YES']
            
            approved_html_names = set()
            for fname in approved_rows['floor_name']:
                if isinstance(fname, str):
                    # Convert 'bms_US-MFA-BV100-1.svg' to 'US-MFA-BV100-1.html'
                    html_name = fname
                    if html_name.startswith('bms_'):
                        html_name = html_name[4:]  # Remove the 'bms_' prefix
                    if html_name.endswith('.svg'):
                        html_name = html_name[:-4] + '.html'  # Replace .svg with .html
                    
                    approved_html_names.add(html_name)
            
            # Filter the directory files by our approved set
            html_files = [f for f in all_html_files if f in approved_html_names]
            print(f"ℹ️ Mappings applied: {len(html_files)} files approved for the viewer.")
            
        except Exception as e:
            print(f"❌ Error processing the mapping file: {e}")
            return
    else:
        # If no mappings file provided, use all of them
        html_files = all_html_files

    if not html_files:
        print("⚠️ No HTML floor plans found (or none approved) to add to the viewer.")
        return

    # Convert Python list to JavaScript array string
    js_array = json.dumps(html_files)

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Equipment Mapping Overlay</title>
    <style>
        body {{ margin: 0; padding: 0; height: 100vh; font-family: sans-serif; background: #222; color: white; overflow: hidden; }}
        
        /* ---------------- LANDING PAGE STYLES ---------------- */
        #landing-page {{
            display: flex;
            align-items: center;
            justify-content: center;
            height: 100vh;
            width: 100vw;
            background: #2a2a2a;
        }}
        
        .landing-content {{
            background: #333;
            padding: 40px 50px;
            border-radius: 8px;
            box-shadow: 0 10px 30px rgba(0,0,0,0.5);
            text-align: center;
            max-width: 500px;
            width: 100%;
        }}
        
        .landing-content h1 {{ margin-top: 0; font-size: 28px; color: #fff; letter-spacing: 0.5px; }}
        .landing-content p {{ color: #aaa; margin-bottom: 30px; line-height: 1.5; font-size: 15px; }}
        
        .landing-content .search-wrapper {{ width: 100%; }}
        .landing-content #landingSearchInput {{
            padding: 12px 12px 12px 40px;
            font-size: 16px;
        }}
        .landing-content .search-icon {{ left: 14px; width: 18px; height: 18px; }}

        /* ---------------- VIEWER UI STYLES ---------------- */
        #viewer-ui {{ display: none; width: 100vw; height: 100vh; position: relative; }}
        
        /* Make the iframe take the full screen */
        #iframe-container {{ border: none; width: 100vw; height: 100vh; display: block; background: #f0f0f0; }}
        
        /* Float the search bar perfectly over the iframe's header */
        #search-container {{ 
            position: absolute; 
            top: 10px; 
            left: 50%; 
            transform: translateX(-50%); 
            z-index: 100; 
            display: flex;
            align-items: center;
            gap: 8px;
        }}
        
        #viewer-ui .search-wrapper {{ width: 300px; }}
        
        #viewerSearchInput {{ 
            padding: 7px 12px 7px 34px; 
            font-size: 14px; 
        }}
        #viewer-ui .search-icon {{ left: 10px; width: 16px; height: 16px; }}

        /* Navigation Buttons */
        .nav-btn {{
            background: #444;
            color: #aaa;
            border: 1px solid #555;
            border-radius: 4px;
            width: 32px;
            height: 32px;
            display: flex;
            align-items: center;
            justify-content: center;
            cursor: pointer;
            transition: all 0.2s;
        }}
        .nav-btn:hover:not(:disabled) {{
            background: #0066ff;
            border-color: #0066ff;
            color: white;
        }}
        .nav-btn:disabled {{
            opacity: 0.5;
            cursor: not-allowed;
        }}
        .nav-btn svg {{ width: 18px; height: 18px; stroke-width: 2.5; }}

        /* ---------------- SHARED SEARCH STYLES ---------------- */
        .search-wrapper {{ position: relative; margin: 0 auto; }}
        
        .search-input {{
            border-radius: 4px; 
            border: 1px solid #555; 
            background: #444; 
            color: white; 
            width: 100%; 
            box-sizing: border-box; 
            transition: border 0.2s; 
        }}
        .search-input:focus {{ outline: none; border-color: #0066ff; background: #555; }}
        
        .search-icon {{ position: absolute; top: 50%; transform: translateY(-50%); pointer-events: none; color: #aaa; }}
        
        .dropdown-content {{ 
            display: none; 
            position: absolute; 
            background-color: #333; 
            width: 100%; 
            max-height: 350px; 
            overflow-y: auto; 
            box-shadow: 0px 8px 16px 0px rgba(0,0,0,0.8); 
            z-index: 101; 
            top: 100%; 
            border-radius: 4px; 
            border: 1px solid #555; 
            margin-top: 5px; 
            box-sizing: border-box; 
        }}
        
        .dropdown-item {{ color: white; padding: 10px 12px; text-decoration: none; display: block; text-align: left; cursor: pointer; font-size: 14px; border-bottom: 1px solid #444; }}
        .dropdown-item:last-child {{ border-bottom: none; }}
        .dropdown-item:hover {{ background-color: #0066ff; }}
    </style>
</head>
<body>
    
    <!-- LANDING PAGE -->
    <div id="landing-page">
        <div class="landing-content">
            <h1>Equipment Mapping Overlay</h1>
            <p>This tool overlays floor plans from ALC BMS and Floorscope to determine which rooms are served by which pieces of equipment</p>
            
            <div class="search-wrapper">
                <svg class="search-icon" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
                    <path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M21 21l-4.35-4.35M11 19a8 8 0 100-16 8 8 0 000 16z"/>
                </svg>
                <input type="text" id="landingSearchInput" class="search-input" placeholder="Search building or floor..." autocomplete="off">
                <div id="landingDropdown" class="dropdown-content"></div>
            </div>
        </div>
    </div>

    <!-- MAIN VIEWER (Hidden until a floor is selected) -->
    <div id="viewer-ui">
        <div id="search-container">
            <button id="prevBtn" class="nav-btn" title="Previous Floor (Left Arrow)">
                <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">
                    <polyline points="15 18 9 12 15 6"></polyline>
                </svg>
            </button>

            <div class="search-wrapper">
                <svg class="search-icon" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
                    <path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M21 21l-4.35-4.35M11 19a8 8 0 100-16 8 8 0 000 16z"/>
                </svg>
                <input type="text" id="viewerSearchInput" class="search-input" placeholder="Search floor..." autocomplete="off">
                <div id="viewerDropdown" class="dropdown-content"></div>
            </div>

            <button id="nextBtn" class="nav-btn" title="Next Floor (Right Arrow)">
                <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">
                    <polyline points="9 18 15 12 9 6"></polyline>
                </svg>
            </button>
        </div>
        <iframe id="iframe-container" src=""></iframe>
    </div>

    <script>
        const files = {js_array};
        const iframe = document.getElementById('iframe-container');
        const landingPage = document.getElementById('landing-page');
        const viewerUI = document.getElementById('viewer-ui');
        
        const prevBtn = document.getElementById('prevBtn');
        const nextBtn = document.getElementById('nextBtn');
        
        let currentIndex = -1; // Keep track of the currently loaded floor plan

        function loadFile(index) {{
            if (files.length === 0 || index < 0 || index >= files.length) return;
            
            currentIndex = index; // Update current index
            
            // Switch from landing page to viewer UI
            landingPage.style.display = 'none';
            viewerUI.style.display = 'block';
            
            const filename = files[index];
            iframe.src = filename;
            
            // Clear both search bars so they are ready for the next search
            document.getElementById('landingSearchInput').value = '';
            document.getElementById('viewerSearchInput').value = '';

            // Update disabled state of navigation buttons
            prevBtn.disabled = (currentIndex === 0);
            nextBtn.disabled = (currentIndex === files.length - 1);
        }}

        // Button click event listeners
        prevBtn.addEventListener('click', () => {{
            if (currentIndex > 0) loadFile(currentIndex - 1);
        }});

        nextBtn.addEventListener('click', () => {{
            if (currentIndex < files.length - 1) loadFile(currentIndex + 1);
        }});

        // Global Keyboard navigation
        document.addEventListener('keydown', (e) => {{
            // Only fire if the viewer UI is open
            if (currentIndex === -1) return;

            // Do not intercept if the user is typing in a search input
            if (document.activeElement.tagName === 'INPUT') return;

            if (e.key === 'ArrowLeft') {{
                if (currentIndex > 0) loadFile(currentIndex - 1);
            }} else if (e.key === 'ArrowRight') {{
                if (currentIndex < files.length - 1) loadFile(currentIndex + 1);
            }}
        }});

        // Reusable function to set up search logic for both the landing page and the top navbar
        function setupSearch(inputId, dropdownId) {{
            const input = document.getElementById(inputId);
            const dropdown = document.getElementById(dropdownId);
            
            input.addEventListener('input', function() {{
                const val = this.value.toLowerCase();
                dropdown.innerHTML = '';
                
                if (!val) {{
                    dropdown.style.display = 'none';
                    return;
                }}
                
                // Find matches and ignore the .html extension for display
                const matches = files.filter(f => f.toLowerCase().includes(val));
                
                if (matches.length > 0) {{
                    matches.forEach(match => {{
                        const div = document.createElement('div');
                        div.className = 'dropdown-item';
                        const cleanName = match.replace('.html', '');
                        div.textContent = cleanName;
                        
                        // Use mousedown instead of click so it fires before the input's blur event
                        div.onmousedown = function() {{
                            const index = files.indexOf(match);
                            loadFile(index);
                            dropdown.style.display = 'none';
                        }};
                        dropdown.appendChild(div);
                    }});
                    dropdown.style.display = 'block';
                }} else {{
                    dropdown.style.display = 'none';
                }}
            }});

            // Hide dropdown when clicking outside
            input.addEventListener('blur', function() {{
                dropdown.style.display = 'none';
            }});
        }}

        // Initialize both search bars
        setupSearch('landingSearchInput', 'landingDropdown');
        setupSearch('viewerSearchInput', 'viewerDropdown');
    </script>
</body>
</html>"""

    output_path = os.path.join(out_dir, "viewer.html")
    with open(output_path, "w", encoding='utf-8') as f:
        f.write(html_content)

    print(f"✅ Viewer created successfully!")
    print(f"Open this file in your browser: {output_path}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate an interactive viewer for floor plans.")
    parser.add_argument("--manual_mappings", type=str, help="Path to an .xlsx file containing mapping approvals", default=None)
    args = parser.parse_args()

    create_viewer(args.manual_mappings)