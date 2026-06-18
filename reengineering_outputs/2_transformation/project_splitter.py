import re
import os

# ==========================================
# CONFIGURATION
# ==========================================
# Q: What does your text file show when a new file starts?
# Look at your text file. Does it say "File: name.c" or just the path?
# Edit the pattern below to match your file format.

# Example: If your file has lines like "File: src/main.c", use r"^File:\s*(.+)"
# Example: If your file just lists paths like "./src/main.c", use r"^\./([\w/\.]+)"
FILE_MARKER_PATTERN = r"^(File|Source|Processing):\s*(.+)" 

INPUT_FILE = "transformation_report.txt"

# ==========================================
# CORE LOGIC
# ==========================================

def parse_project_file(filename):
    """Splits the big text file into a dictionary of individual file contents."""
    
    if not os.path.exists(filename):
        print(f"Error: {filename} not found.")
        return {}

    with open(filename, 'r', encoding='utf-8', errors='ignore') as f:
        lines = f.readlines()

    files_data = {}
    current_file_name = "Unknown_File_0"
    current_content = []

    # Regex to find the start of a new file
    marker_regex = re.compile(FILE_MARKER_PATTERN, re.IGNORECASE)

    print("Scanning text file for file markers...")

    for line in lines:
        match = marker_regex.match(line.strip())
        
        # If we find a marker (e.g., "File: main.c")
        if match:
            # Save the PREVIOUS file's content
            if current_content:
                files_data[current_file_name] = "".join(current_content)
            
            # Start the NEW file
            # group(2) is usually the filename in "File: name"
            current_file_name = match.group(2).strip()
            current_content = [line] # Keep the header line or clear it? 
                                    # Usually we clear it for clean code analysis:
            current_content = [] 
        else:
            current_content.append(line)

    # Save the last file
    if current_content:
        files_data[current_file_name] = "".join(current_content)

    return files_data

def analyze_individual_files(files_data):
    """Generates Metrics and Docs for each found file."""
    
    # Folders for output
    os.makedirs("repository_metrics", exist_ok=True)
    os.makedirs("repository_docs", exist_ok=True)

    summary_report = []
    summary_report.append("="*60)
    summary_report.append("SCORE/RM DETAILED METRICATION REPORT")
    summary_report.append("="*60)
    summary_report.append(f"{'Filename':<30} | {'LOC':<6} | {'Complexity':<10} | {'GOTOs':<6}")
    summary_report.append("-" * 60)

    for filename, content in files_data.items():
        # Skip empty sections
        if not content.strip(): continue

        lines = content.split('\n')
        
        # --- Metrication ---
        loc = len([l for l in lines if l.strip()])
        
        # Counting Logic (Same as before)
        ifs = len(re.findall(r'\bif\b', content))
        fors = len(re.findall(r'\bfor\b', content))
        whiles = len(re.findall(r'\bwhile\b', content))
        cases = len(re.findall(r'\bcase\b', content))
        gotos = len(re.findall(r'\bgoto\b', content))
        
        complexity = (ifs + fors + whiles + cases) + 1
        
        # Add to summary
        clean_name = os.path.basename(filename)
        summary_report.append(f"{clean_name:<30} | {loc:<6} | {complexity:<10} | {gotos:<6}")

        # --- Documentation (Flow) ---
        doc_lines = []
        doc_lines.append(f"LOGIC FLOW FOR: {clean_name}")
        doc_lines.append("-" * 40)
        
        # Simple parser for flow
        for i, line in enumerate(lines, 1):
            if re.search(r'\bif\b', line):
                doc_lines.append(f"[L{i}] DECISION (IF)")
            elif re.search(r'\bfor\b|\bwhile\b', line):
                doc_lines.append(f"[L{i}] LOOP")
            elif re.search(r'\breturn\b', line):
                doc_lines.append(f"[L{i}] EXIT (Return)")
        
        # Save individual doc file
        safe_filename = clean_name.replace('/', '_').replace('\\', '_')
        with open(f"repository_docs/{safe_filename}_flow.txt", 'w') as f:
            f.write('\n'.join(doc_lines))

    # Write the final summary report
    with open("repository_metrics/summary_report.txt", 'w') as f:
        f.write('\n'.join(summary_report))
    
    print("\nProcessing Complete!")
    print(f"Analyzed {len(files_data)} files.")
    print("Check 'repository_metrics/summary_report.txt' for the breakdown.")

# ==========================================
# MAIN EXECUTION
# ==========================================
if __name__ == "__main__":
    # Step 1: Split the big file
    project_files = parse_project_file(INPUT_FILE)
    
    if not project_files:
        print("\nWARNING: No file markers found.")
        print("Your text file looks like one giant block of code.")
        print("Please open 'syntax_analysis.txt' and check what indicates a new file.")
        print("Edit the 'FILE_MARKER_PATTERN' variable in this script.")
    else:
        # Step 2: Run analysis on split files
        analyze_individual_files(project_files)
