import os
import json

# Your output directory
out_dir = "/usr/local/google/home/aadalen/Documents/floor-plan-overlay/interactive_floor_plans"

def create_viewer():
    if not os.path.exists(out_dir):
        print(f"❌ Directory not found: {out_dir}")
        return

    # Grab all HTML files except the viewer itself
    html_files = sorted([f for f in os.listdir(out_dir) if f.endswith('.html') and f != 'viewer.html'])
    
    if not html_files:
        print("⚠️ No HTML floor plans found in the directory.")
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
        }}
        
        #viewer-ui .search-wrapper {{ width: 300px; }}
        
        #viewerSearchInput {{ 
            padding: 7px 12px 7px 34px; 
            font-size: 14px; 
        }}
        #viewer-ui .search-icon {{ left: 10px; width: 16px; height: 16px; }}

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
            <div class="search-wrapper">
                <svg class="search-icon" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
                    <path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M21 21l-4.35-4.35M11 19a8 8 0 100-16 8 8 0 000 16z"/>
                </svg>
                <input type="text" id="viewerSearchInput" class="search-input" placeholder="Search floor..." autocomplete="off">
                <div id="viewerDropdown" class="dropdown-content"></div>
            </div>
        </div>
        <iframe id="iframe-container" src=""></iframe>
    </div>

    <script>
        const files = {js_array};
        const iframe = document.getElementById('iframe-container');
        const landingPage = document.getElementById('landing-page');
        const viewerUI = document.getElementById('viewer-ui');

        function loadFile(index) {{
            if (files.length === 0) return;
            
            // Switch from landing page to viewer UI
            landingPage.style.display = 'none';
            viewerUI.style.display = 'block';
            
            const filename = files[index];
            iframe.src = filename;
            
            // Clear both search bars so they are ready for the next search
            document.getElementById('landingSearchInput').value = '';
            document.getElementById('viewerSearchInput').value = '';
        }}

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
    create_viewer()