import os
import re

def run_metrication_and_documentation(input_file):
    # Check if file exists
    if not os.path.exists(input_file):
        print(f"Error: File '{input_file}' not found.")
        return

    output_dir = os.path.dirname(os.path.abspath(input_file)) or os.getcwd()

    # Read the content
    with open(input_file, 'r', encoding='utf-8', errors='ignore') as f:
        content = f.read()
        lines = content.split('\n')

    # ==========================================
    # 1. METRICATION (Interface 1)
    # ==========================================
    # In the Transformation layer, we measure control flow structures
    # to quantify "Spaghetti Code".
    
    # We use Regex to find keywords. 
    # \b ensures we match whole words only (e.g., 'goto' but not 'gotouch')
    
    goto_count = len(re.findall(r'\bgoto\b', content, re.IGNORECASE))
    if_count = len(re.findall(r'\bif\b', content, re.IGNORECASE))
    while_count = len(re.findall(r'\bwhile\b', content, re.IGNORECASE))
    for_count = len(re.findall(r'\bfor\b', content, re.IGNORECASE))
    loc_count = len([line for line in lines if line.strip()]) # Lines of Code (non-empty)

    # Cyclomatic Complexity (V(G)) = Edges - Nodes + 2
    # Simplified formula for metrication: Decisions + 1
    decisions = if_count + for_count + while_count
    cyclomatic_complexity = decisions + 1

    metrics_output = []
    metrics_output.append("="*40)
    metrics_output.append("METRICATION REPORT (Before Transformation)")
    metrics_output.append("="*40)
    metrics_output.append(f"Total Lines of Code (LOC): {loc_count}")
    metrics_output.append(f"GOTO Statements: {goto_count}")
    metrics_output.append(f"IF Statements: {if_count}")
    metrics_output.append(f"Loops (For/While): {for_count + while_count}")
    metrics_output.append("-" * 40)
    metrics_output.append(f"Cyclomatic Complexity: {cyclomatic_complexity}")
    spaghetti_score = f"{goto_count / loc_count:.4f}" if loc_count else "N/A"
    metrics_output.append(f"Spaghetti Score (GOTO density): {spaghetti_score}")
    metrics_output.append("="*40)

    # Save Metrics to file
    metrics_path = os.path.join(output_dir, 'metrics_report.txt')
    with open(metrics_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(metrics_output))
    
    print(f"Metrication complete. Saved to '{metrics_path}'.")

    # ==========================================
    # 2. DOCUMENTATION (Interface 2)
    # ==========================================
    # Generating a Text-Based Logic Flow Diagram (CFG representation)
    
    doc_output = []
    doc_output.append("="*40)
    doc_output.append("DOCUMENTATION: Logic Flow Diagram")
    doc_output.append("="*40)
    doc_output.append("This represents the flow found in the Syntax Analysis.\n")

    # A simple parser to visualize flow
    for line_num, line in enumerate(lines, 1):
        line = line.strip()
        if not line: 
            continue
        
        # Identify control flow keywords to build the documentation
        if re.search(r'\bgoto\b', line, re.IGNORECASE):
            match = re.search(r'\bgoto\s+(\w+)', line, re.IGNORECASE)
            label = match.group(1) if match else "UNKNOWN"
            doc_output.append(f"[Line {line_num}] JUMP -> (Label: {label})")
            
        elif re.search(r'\bif\b', line, re.IGNORECASE):
            doc_output.append(f"[Line {line_num}] DECISION (IF) ->")
            doc_output.append("    |--> TRUE Branch")
            
        elif re.search(r'\belse\b', line, re.IGNORECASE):
            doc_output.append("    |--> FALSE Branch (ELSE)")
            
        elif re.search(r'\bfor\b|\bwhile\b', line, re.IGNORECASE):
            doc_output.append(f"[Line {line_num}] LOOP (Iteration) ->")
            
        elif re.search(r'\breturn\b', line, re.IGNORECASE):
            doc_output.append(f"[Line {line_num}] EXIT (Return)")
            
        else:
            # Standard processing node
            doc_output.append(f"[Line {line_num}] Process: {line[:30]}...")

    doc_output.append("\n" + "="*40)
    doc_output.append("END OF FLOW DOCUMENTATION")

    # Save Documentation to file
    documentation_path = os.path.join(output_dir, 'documentation_flow.txt')
    with open(documentation_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(doc_output))

    print(f"Documentation complete. Saved to '{documentation_path}'.")

# ==========================================
# Main Execution
# ==========================================
if __name__ == "__main__":
    # Make sure your file is named correctly here
    input_filename = 'transformation_report.txt'
    run_metrication_and_documentation(input_filename)
