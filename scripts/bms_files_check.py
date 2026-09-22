import os
from pathlib import Path
import openpyxl

def generate_file_list_excel():
    # Prompt the user for an absolute directory path
    dir_input = input("Enter the absolute path to the directory (e.g., /var/www/html): ").strip()

    # Validate that the path is absolute
    if not os.path.isabs(dir_input):
        print("Error: The path provided is not an absolute path.")
        return

    target_dir = Path(dir_input)

    # Validate that the directory exists
    if not target_dir.exists() or not target_dir.is_dir():
        print(f"Error: The directory '{target_dir}' does not exist or is not a valid directory.")
        return

    # Prompt the user to choose between SVG and HTML
    while True:
        choice = input("Which file type would you like to count and list? (Enter 'svg' or 'html'): ").strip().lower()
        if choice in ['svg', 'html']:
            break
        print("Invalid input. Please type exactly 'svg' or 'html'.")

    # Find and count the chosen files (case-insensitive extension check)
    matched_files = [f.name for f in target_dir.iterdir() if f.is_file() and f.suffix.lower() == f'.{choice}']
    file_count = len(matched_files)

    print(f"\nFound {file_count} {choice.upper()} file(s) in '{target_dir}'.")

    if file_count == 0:
        print("No Excel file will be generated since no files were found.")
        return

    try:
        # Initialize a new Excel workbook and set dynamic titles
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = f"{choice.upper()} Files"

        # Add a header row
        ws.append(["File Name"])

        # Add each file name to a new row
        for file_name in matched_files:
            ws.append([file_name])

        # Define dynamic output path
        output_file = f"{choice}_files_list.xlsx"
        wb.save(output_file)
        
        print(f"Success! A list of the {file_count} file(s) has been written to '{output_file}'.")

    except Exception as e:
        print(f"An error occurred while creating the Excel file: {e}")

if __name__ == "__main__":
    generate_file_list_excel()