"""
AST Dump → Control Flow Graph (DOT file)
-----------------------------------------
Reads a Python AST dump from a .txt file and produces a .dot file
representing the Control Flow Graph (CFG).

Usage:
    python ast_to_cfg.py <input.txt> <output.dot>

Then render with Graphviz:
    dot -Tpng output.dot -o cfg.png
    dot -Tsvg output.dot -o cfg.svg
"""

import ast
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Optional

DEFAULT_OUTPUT_DIR = "cfg_outputs"
DOT_SUBDIR = "dot"
PDF_SUBDIR = "pdf"


# ── Node representation ───────────────────────────────────────────────────────

@dataclass
class CFGNode:
    id: int
    label: str
    shape: str = "box"          # box | diamond | ellipse
    color: str = "lightblue"    # fill color


@dataclass
class CFGEdge:
    src: int
    dst: int
    label: str = ""


# ── CFG Builder ───────────────────────────────────────────────────────────────

class CFGBuilder(ast.NodeVisitor):
    def __init__(self):
        self.nodes: list[CFGNode] = []
        self.edges: list[CFGEdge] = []
        self._counter = 0
        self._current: Optional[int] = None   # id of current "exit" node
        self._func_entry: dict[str, int] = {}  # funcname → entry node id

    # ── helpers ───────────────────────────────────────────────────────────────

    def _new_node(self, label: str, shape="box", color="lightblue") -> int:
        nid = self._counter
        self._counter += 1
        # Escape quotes inside labels
        safe_label = label.replace('"', '\\"').replace('\n', '\\n')
        self.nodes.append(CFGNode(nid, safe_label, shape, color))
        return nid

    def _link(self, src: int, dst: int, label: str = ""):
        if src is not None:
            self.edges.append(CFGEdge(src, dst, label))

    def _visit_body(self, stmts: list[ast.stmt], entry: int) -> int:
        """
        Walk a list of statements sequentially.
        Returns the id of the last node produced (the 'exit' of the block).
        """
        current = entry
        for stmt in stmts:
            current = self._visit_stmt(stmt, current)
        return current

    # ── statement dispatcher ──────────────────────────────────────────────────

    def _visit_stmt(self, node: ast.stmt, prev: int) -> int:
        method = "_cfg_" + node.__class__.__name__
        handler = getattr(self, method, self._cfg_generic)
        return handler(node, prev)

    # ── statement handlers ────────────────────────────────────────────────────

    def _cfg_generic(self, node: ast.stmt, prev: int) -> int:
        label = self._stmt_label(node)
        nid = self._new_node(label)
        self._link(prev, nid)
        return nid

    def _cfg_FunctionDef(self, node: ast.FunctionDef, prev: int) -> int:
        return self._handle_funcdef(node, prev)

    def _cfg_AsyncFunctionDef(self, node: ast.AsyncFunctionDef, prev: int) -> int:
        return self._handle_funcdef(node, prev)

    def _handle_funcdef(self, node, prev: int) -> int:
        args = [a.arg for a in node.args.args]
        entry = self._new_node(
            f"def {node.name}({', '.join(args)})",
            shape="ellipse", color="lightyellow"
        )
        self._link(prev, entry)
        self._func_entry[node.name] = entry
        exit_node = self._visit_body(node.body, entry)
        ret = self._new_node(f"return [{node.name}]", shape="ellipse", color="lightyellow")
        self._link(exit_node, ret)
        return ret

    def _cfg_If(self, node: ast.If, prev: int) -> int:
        cond_label = f"if {ast.unparse(node.test)}"
        cond = self._new_node(cond_label, shape="diamond", color="lightyellow")
        self._link(prev, cond)

        # True branch
        true_exit = self._visit_body(node.body, cond)
        # use a labelled edge
        if self.edges and self.edges[-len(node.body)].src == cond:
            pass  # edge already made inside visit_body
        # patch the first edge out of cond to carry "True"
        for e in self.edges:
            if e.src == cond and e.label == "":
                e.label = "True"
                break

        # False / elif branch
        if node.orelse:
            false_exit = self._visit_body(node.orelse, cond)
            # patch edge label
            patched = False
            for e in self.edges:
                if e.src == cond and e.label == "" and not patched:
                    e.label = "False"
                    patched = True
        else:
            false_exit = cond

        # Merge node
        merge = self._new_node("merge", shape="ellipse", color="lightgray")
        self._link(true_exit, merge)
        if false_exit != cond:
            self._link(false_exit, merge)
        else:
            self._link(cond, merge, "False")
        return merge

    def _cfg_For(self, node: ast.For, prev: int) -> int:
        header_label = f"for {ast.unparse(node.target)} in {ast.unparse(node.iter)}"
        header = self._new_node(header_label, shape="diamond", color="lightgreen")
        self._link(prev, header)

        body_exit = self._visit_body(node.body, header)
        self._link(body_exit, header, "loop")   # back-edge

        exit_node = self._new_node("for-exit", shape="ellipse", color="lightgray")
        self._link(header, exit_node, "done")
        return exit_node

    def _cfg_While(self, node: ast.While, prev: int) -> int:
        header_label = f"while {ast.unparse(node.test)}"
        header = self._new_node(header_label, shape="diamond", color="lightgreen")
        self._link(prev, header)

        body_exit = self._visit_body(node.body, header)
        self._link(body_exit, header, "loop")   # back-edge

        exit_node = self._new_node("while-exit", shape="ellipse", color="lightgray")
        self._link(header, exit_node, "False")
        return exit_node

    def _cfg_Try(self, node: ast.Try, prev: int) -> int:
        try_enter = self._new_node("try", shape="ellipse", color="lightyellow")
        self._link(prev, try_enter)
        try_exit = self._visit_body(node.body, try_enter)

        exits = [try_exit]
        for handler in node.handlers:
            exc = handler.type
            exc_label = f"except {ast.unparse(exc)}" if exc else "except"
            exc_node = self._new_node(exc_label, shape="diamond", color="lightsalmon")
            self._link(try_enter, exc_node, "exception")
            h_exit = self._visit_body(handler.body, exc_node)
            exits.append(h_exit)

        merge = self._new_node("try-merge", shape="ellipse", color="lightgray")
        for e in exits:
            self._link(e, merge)
        return merge

    def _cfg_Return(self, node: ast.Return, prev: int) -> int:
        val = ast.unparse(node.value) if node.value else ""
        nid = self._new_node(f"return {val}", shape="ellipse", color="lightsalmon")
        self._link(prev, nid)
        return nid

    def _cfg_Assign(self, node: ast.Assign, prev: int) -> int:
        label = ast.unparse(node)
        nid = self._new_node(label)
        self._link(prev, nid)
        return nid

    def _cfg_AugAssign(self, node: ast.AugAssign, prev: int) -> int:
        label = ast.unparse(node)
        nid = self._new_node(label)
        self._link(prev, nid)
        return nid

    def _cfg_AnnAssign(self, node: ast.AnnAssign, prev: int) -> int:
        label = ast.unparse(node)
        nid = self._new_node(label)
        self._link(prev, nid)
        return nid

    def _cfg_Expr(self, node: ast.Expr, prev: int) -> int:
        label = ast.unparse(node.value)
        nid = self._new_node(label)
        self._link(prev, nid)
        return nid

    def _cfg_Import(self, node: ast.Import, prev: int) -> int:
        names = ", ".join(a.name for a in node.names)
        nid = self._new_node(f"import {names}", color="lightgray")
        self._link(prev, nid)
        return nid

    def _cfg_ImportFrom(self, node: ast.ImportFrom, prev: int) -> int:
        names = ", ".join(a.name for a in node.names)
        nid = self._new_node(f"from {node.module} import {names}", color="lightgray")
        self._link(prev, nid)
        return nid

    # ── label fallback ────────────────────────────────────────────────────────

    def _stmt_label(self, node: ast.stmt) -> str:
        try:
            return ast.unparse(node)
        except Exception:
            return node.__class__.__name__


# ── DOT emitter ───────────────────────────────────────────────────────────────

def emit_dot(nodes: list[CFGNode], edges: list[CFGEdge], title: str) -> str:
    lines = [
        f'digraph "{title}" {{',
        '    rankdir=TB;',
        '    node [fontname="Helvetica" fontsize=11];',
        '    edge [fontname="Helvetica" fontsize=10];',
        '',
    ]

    for n in nodes:
        lines.append(
            f'    {n.id} [label="{n.label}" shape={n.shape} '
            f'style=filled fillcolor="{n.color}"];'
        )

    lines.append('')

    for e in edges:
        label_part = f' [label="{e.label}"]' if e.label else ''
        lines.append(f'    {e.src} -> {e.dst}{label_part};')

    lines.append('}')
    return '\n'.join(lines)


def build_dot_from_tree(tree: ast.AST, title: str) -> tuple[str, int, int]:
    builder = CFGBuilder()

    # Start node
    start = builder._new_node("START", shape="ellipse", color="lightgreen")
    current = start

    # Walk top-level statements
    for node in ast.walk(tree):
        if isinstance(node, ast.Module):
            current = builder._visit_body(node.body, start)
            break

    # End node
    end = builder._new_node("END", shape="ellipse", color="lightsalmon")
    builder._link(current, end)

    dot_content = emit_dot(builder.nodes, builder.edges, title)
    return dot_content, len(builder.nodes), len(builder.edges)


def extract_python_files_from_report(report_path: str) -> list[str]:
    patterns = [
        re.compile(r"^(?:\./)?(.+?\.py):\d+:", re.IGNORECASE),
        re.compile(r"^(?:File|Source|Processing):\s*(.+?\.py)\s*$", re.IGNORECASE),
    ]

    with open(report_path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    files = []
    seen = set()

    for line in lines:
        stripped = line.strip()
        for pattern in patterns:
            match = pattern.match(stripped)
            if match:
                raw_path = match.group(1)
                if raw_path not in seen:
                    files.append(raw_path)
                    seen.add(raw_path)
                break

    return files


def resolve_report_path(raw_path: str, report_dir: str) -> Optional[str]:
    candidates = []
    if os.path.isabs(raw_path):
        candidates.append(raw_path)
    else:
        stripped = raw_path.lstrip("./")
        candidates.append(os.path.join(report_dir, raw_path))
        candidates.append(os.path.join(report_dir, stripped))
        repo_root = os.path.abspath(os.path.join(report_dir, "..", ".."))
        candidates.append(os.path.join(repo_root, raw_path))
        candidates.append(os.path.join(repo_root, stripped))

    for path in candidates:
        if os.path.exists(path):
            return path

    return None


def ensure_parent_dir(path: str) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)


def get_pdf_path(dot_path: str, pdf_dir: Optional[str] = None) -> str:
    base_name = os.path.splitext(os.path.basename(dot_path))[0]
    if pdf_dir:
        return os.path.join(pdf_dir, f"{base_name}.pdf")
    return os.path.splitext(dot_path)[0] + ".pdf"


def write_dot_and_pdf(dot_content: str, dot_path: str, pdf_path: Optional[str]) -> None:
    ensure_parent_dir(dot_path)
    with open(dot_path, "w", encoding="utf-8") as f:
        f.write(dot_content)

    print(f"[OK] DOT file written: {dot_path}")

    pdf_path = pdf_path or get_pdf_path(dot_path)
    ensure_parent_dir(pdf_path)

    try:
        subprocess.run(
            ["dot", "-Tpdf", dot_path, "-o", pdf_path],
            check=True,
            capture_output=True,
            text=True,
        )
        print(f"[OK] PDF written: {pdf_path}")
    except FileNotFoundError:
        print("[WARN] Graphviz 'dot' not found. Install Graphviz to render PDF.")
    except subprocess.CalledProcessError as exc:
        print("[WARN] Graphviz failed to render the PDF.")
        if exc.stderr:
            print(exc.stderr.strip())


# ── AST dump parser ───────────────────────────────────────────────────────────

def load_ast_from_dump(txt_path: str) -> ast.AST:
    """
    The txt file may contain either:
      (a) A raw Python AST dump string  → we reconstruct via ast.parse on source
      (b) Actual Python source code      → we parse it directly
    We try (b) first since ast.literal_eval can't reconstruct a full AST object
    from a dump string — the standard workflow is to keep the original source.
    """
    with open(txt_path, "r", encoding="utf-8") as f:
        content = f.read().strip()

    # Try parsing as Python source first
    try:
        tree = ast.parse(content)
        print("[INFO] Parsed content as Python source code.")
        return tree
    except SyntaxError:
        pass

    # If it starts with "Module(" it's likely an ast.dump output
    # We can't reconstruct a real AST from a dump string directly,
    # but we can extract function/class names and build a skeleton CFG.
    # For a proper CFG, the original .py source is needed.
    raise ValueError(
        "Could not parse the file as Python source.\n"
        "If your report is a pure ast.dump() string (not source code),\n"
        "please provide the original .py file instead — ast.dump output\n"
        "cannot be re-parsed into a live AST object by Python's ast module.\n\n"
        "Tip: run this script directly on your .py source files for best results."
    )


# ── main ──────────────────────────────────────────────────────────────────────

def main():
    if any(arg in ("-h", "--help") for arg in sys.argv[1:]):
        print(__doc__)
        sys.exit(0)

    input_path = sys.argv[1] if len(sys.argv) > 1 else "transformation_report.txt"

    if len(sys.argv) > 2:
        output_path = sys.argv[2]
        single_pdf_path = None
    else:
        default_dot_dir = os.path.join(DEFAULT_OUTPUT_DIR, DOT_SUBDIR)
        default_pdf_dir = os.path.join(DEFAULT_OUTPUT_DIR, PDF_SUBDIR)
        output_path = os.path.join(default_dot_dir, "output.dot")
        single_pdf_path = get_pdf_path(output_path, default_pdf_dir)

    if not os.path.exists(input_path):
        print(f"[ERROR] File not found: {input_path}")
        sys.exit(1)

    print(f"[INFO] Reading: {input_path}")
    try:
        tree = load_ast_from_dump(input_path)
        title = os.path.basename(input_path).replace(".txt", "")
        dot_content, node_count, edge_count = build_dot_from_tree(tree, title)
        write_dot_and_pdf(dot_content, output_path, single_pdf_path)
        print(f"     Nodes : {node_count}")
        print(f"     Edges : {edge_count}")
        return
    except ValueError:
        pass

    report_dir = os.path.dirname(os.path.abspath(input_path)) or os.getcwd()
    raw_files = extract_python_files_from_report(input_path)
    if not raw_files:
        print("[ERROR] No Python files found in the report.")
        sys.exit(1)

    resolved_files = []
    for raw_path in raw_files:
        resolved = resolve_report_path(raw_path, report_dir)
        if resolved:
            resolved_files.append((raw_path, resolved))
        else:
            print(f"[WARN] Missing file referenced in report: {raw_path}")

    if not resolved_files:
        print("[ERROR] No report files could be resolved on disk.")
        sys.exit(1)

    output_dir = os.path.dirname(os.path.abspath(output_path)) or os.getcwd()
    dot_dir = os.path.join(output_dir, DOT_SUBDIR)
    pdf_dir = os.path.join(output_dir, PDF_SUBDIR)
    print(f"[INFO] Report mode: generating CFG for {len(resolved_files)} file(s)")

    for raw_path, abs_path in resolved_files:
        try:
            with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
                source = f.read()
            tree = ast.parse(source)
        except SyntaxError as exc:
            print(f"[WARN] Skipping (parse error): {raw_path} ({exc})")
            continue

        safe_name = raw_path.lstrip("./").replace("/", "_").replace("\\", "_")
        safe_name = os.path.splitext(safe_name)[0]
        file_output_path = os.path.join(dot_dir, f"{safe_name}.dot")
        pdf_path = get_pdf_path(file_output_path, pdf_dir)

        title = os.path.basename(raw_path).replace(".py", "")
        dot_content, node_count, edge_count = build_dot_from_tree(tree, title)
        write_dot_and_pdf(dot_content, file_output_path, pdf_path)
        print(f"     Nodes : {node_count}")
        print(f"     Edges : {edge_count}")


if __name__ == "__main__":
    main()
