import os
import json

# Your output directory
root_dir = os.path.dirname(os.path.abspath(__file__))
out_dir = os.path.join(root_dir, "interactive_floor_plans")

# Path to the HTML template (assumes it's in the same directory as this Python script)
template_path = os.path.join(os.path.dirname(__file__), "viewer_template.html")

def create_viewer():
    if not os.path.exists(out_dir):
        print(f"❌ Directory not found: {out_dir}")
        return

    if not os.path.exists(template_path):
        print(f"❌ Template file not found: {template_path}")
        print("   Make sure 'viewer_template.html' is in the same directory as this script.")
        return

    # Grab all HTML files except the viewer itself
    html_files = sorted([f for f in os.listdir(out_dir) if f.endswith('.html') and f != 'viewer.html'])

    if not html_files:
        print("⚠️ No HTML floor plans found to add to the viewer.")
        return

    # Convert Python list to JavaScript array string
    js_array = json.dumps(html_files)

    # Read the HTML template
    with open(template_path, "r", encoding='utf-8') as f:
        html_content = f.read()

    # Inject the JavaScript array into the template
    html_content = html_content.replace("__JS_ARRAY__", js_array)

    output_path = os.path.join(out_dir, "viewer.html")
    with open(output_path, "w", encoding='utf-8') as f:
        f.write(html_content)

    print(f"✅ Viewer created successfully!")
    print(f"Open this file in your browser: {output_path}")

if __name__ == "__main__":
    create_viewer()