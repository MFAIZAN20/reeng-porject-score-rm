import json
import os
import re
from collections import defaultdict
from datetime import date

# ==========================================
# CONFIGURATION
# ==========================================
INPUT_FILE = "transformation_report.txt" # Your pasted report file

# ==========================================
# CORE LOGIC
# ==========================================

def process_transformation_report(filename):
    if not os.path.exists(filename):
        print(f"Error: {filename} not found.")
        return

    output_dir = os.path.dirname(os.path.abspath(filename)) or os.getcwd()
    repository_metrics_dir = os.path.join(output_dir, "repository_metrics")
    repository_docs_dir = os.path.join(output_dir, "repository_docs")
    transformed_code_dir = os.path.join(output_dir, "transformed_code")

    with open(filename, 'r', encoding='utf-8', errors='ignore') as f:
        lines = f.readlines()

    # Data structures to hold our analysis
    # key: filename, value: list of line numbers
    file_violations = defaultdict(list) 
    
    # Regex to match lines like: "./httpie/cli/argparser.py:55:..."
    # Group 1: File path
    # Group 2: Line number
    pattern = re.compile(r"^(.+?\.py):(\d+):")

    print("Processing Transformation Report...")

    for line in lines:
        match = pattern.match(line.strip())
        if match:
            filepath = match.group(1)
            lineno = match.group(2)
            file_violations[filepath].append(lineno)

    # ==========================================
    # 1. METRICATION (Interface 1)
    # ==========================================
    os.makedirs(repository_metrics_dir, exist_ok=True)
    
    metrics_output = []
    metrics_output.append("="*60)
    metrics_output.append("METRICATION: Refactoring Candidates (Deep Nesting)")
    metrics_output.append("="*60)
    metrics_output.append(f"{'Filename':<40} | {'Violation Count':<15}")
    metrics_output.append("-" * 60)

    total_violations = 0

    # Sort files by who has the most problems (worst code first)
    sorted_files = sorted(file_violations.items(), key=lambda x: len(x[1]), reverse=True)

    for filepath, violations in sorted_files:
        count = len(violations)
        total_violations += count
        # Clean up path for display
        display_name = os.path.basename(filepath)
        metrics_output.append(f"{display_name:<40} | {count:<15}")

    metrics_output.append("-" * 60)
    metrics_output.append(f"TOTAL VIOLATIONS: {total_violations}")
    metrics_output.append("="*60)

    summary_report_path = os.path.join(repository_metrics_dir, "summary_report.txt")
    with open(summary_report_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(metrics_output))

    # ==========================================
    # 2. DOCUMENTATION (Interface 2)
    # ==========================================
    os.makedirs(repository_docs_dir, exist_ok=True)
    
    # Create one document per file listing the specific lines to fix
    for filepath, violations in file_violations.items():
        clean_name = os.path.basename(filepath)
        doc_content = []
        doc_content.append(f"REFACTORING PLAN FOR: {clean_name}")
        doc_content.append("-" * 40)
        doc_content.append("The following lines contain Deep Nesting (12+ spaces).")
        doc_content.append("Action Required: Apply 'Guard Clauses' or Extract Methods.\n")
        
        for v in violations:
            doc_content.append(f" - Line {v}")

        safe_filename = clean_name.replace('/', '_')
        with open(os.path.join(repository_docs_dir, f"{safe_filename}_plan.txt"), 'w', encoding='utf-8') as f:
            f.write('\n'.join(doc_content))

    # ==========================================
    # 3. FUNCTION/FUNCTION (FF CODE HANDOFF)
    # ==========================================
    # Do NOT copy source code here.
    # We carry forward a code-reference manifest for the next layer.
    os.makedirs(transformed_code_dir, exist_ok=True)

    manifest_files = []
    total_unique_hotspots = 0
    for filepath, violations in sorted(
        file_violations.items(),
        key=lambda item: len(item[1]),
        reverse=True,
    ):
        line_numbers = sorted({int(v) for v in violations})
        total_unique_hotspots += len(line_numbers)
        manifest_files.append({
            "source_path": filepath,
            "hotspot_lines": line_numbers,
            "transformation_status": "identified_not_applied",
            "ff_input_for_next_stage": filepath,
        })

    manifest = {
        "model": "SCORE/RM",
        "stage": "2_transformation",
        "generated_on": date.today().isoformat(),
        "code_representation": "reference_manifest",
        "note": "FF handoff uses source references + hotspot mappings, not copied code.",
        "summary": {
            "files": len(manifest_files),
            "hotspots_unique": total_unique_hotspots,
            "hotspots_occurrence": total_violations,
        },
        "artifacts": {
            "metrics": os.path.relpath(summary_report_path, output_dir),
            "documentation": "repository_docs/*_plan.txt",
            "code_handoff": "transformed_code/ff_code_manifest.json",
        },
        "files": manifest_files,
    }

    manifest_path = os.path.join(transformed_code_dir, "ff_code_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    print(f"Analysis Complete.")
    print(f"Processed {len(file_violations)} files with {total_violations} total issues.")
    print(f"Check '{summary_report_path}' for the counts.")
    print(f"FF code handoff manifest written to '{manifest_path}'.")

# ==========================================
# MAIN
# ==========================================
if __name__ == "__main__":
    process_transformation_report(INPUT_FILE)
