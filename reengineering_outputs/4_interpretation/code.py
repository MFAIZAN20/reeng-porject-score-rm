#!/usr/bin/env python3
"""
Interpretation Layer Stage (SCORE/RM) - Chained from Normalization

Input artifacts (from previous stage):
  - reengineering_outputs/3_normalization/normalized_code/**.py
  - reengineering_outputs/3_normalization/metrics.txt
  - reengineering_outputs/3_normalization/documentation.txt

Output artifacts:
  - reengineering_outputs/4_interpretation/metrics.txt
  - reengineering_outputs/4_interpretation/documentation.txt
  - reengineering_outputs/4_interpretation/interpreted_code/ff_code_manifest.json
"""

from __future__ import annotations

import argparse
import ast
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Dict, List, Set, Tuple


SIDE_EFFECT_CALLS = {
    "print",
    "open",
    "input",
    "setattr",
    "delattr",
    "exit",
    "quit",
}

BUILTIN_NAMES = set(dir(__builtins__))


@dataclass(frozen=True)
class StageConfig:
    project_root: Path
    stage3_code_dir: Path
    stage3_metrics: Path
    stage3_docs: Path
    output_dir: Path

    @property
    def interpreted_code_dir(self) -> Path:
        return self.output_dir / "interpreted_code"


@dataclass(frozen=True)
class FunctionFinding:
    name: str
    lineno: int
    end_lineno: int
    kind: str
    global_reads: List[str]
    global_writes: List[str]
    side_effect_calls: List[str]
    self_state_writes: int
    classification: str


@dataclass(frozen=True)
class FileFinding:
    relative_path: str
    normalized_input_path: str
    parse_error: str | None
    module_globals: List[str]
    functions: List[FunctionFinding]


@dataclass(frozen=True)
class StageResult:
    files: List[FileFinding]


def resolve_path(path: Path, project_root: Path) -> Path:
    if path.is_absolute():
        return path
    if path.exists():
        return path.resolve()
    return (project_root / path).resolve()


def iter_python_files(root: Path) -> List[Path]:
    return sorted(p for p in root.rglob("*.py") if p.is_file())


def extract_module_globals(tree: ast.AST) -> Set[str]:
    module_globals: Set[str] = set()
    if not isinstance(tree, ast.Module):
        return module_globals

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(node, ast.Assign):
            for target in node.targets:
                module_globals.update(extract_target_names(target))
        elif isinstance(node, ast.AnnAssign):
            module_globals.update(extract_target_names(node.target))
        elif isinstance(node, ast.AugAssign):
            module_globals.update(extract_target_names(node.target))
    return module_globals


def extract_target_names(target: ast.AST) -> Set[str]:
    names: Set[str] = set()
    if isinstance(target, ast.Name):
        names.add(target.id)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            names.update(extract_target_names(elt))
    return names


def called_name(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        parts = []
        cur: ast.AST | None = func
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        parts.reverse()
        return ".".join(parts)
    return "<dynamic-call>"


class FunctionAnalyzer(ast.NodeVisitor):
    def __init__(self, module_globals: Set[str]):
        self.module_globals = module_globals
        self.local_defs: Set[str] = set()
        self.global_declared: Set[str] = set()
        self.read_names: List[str] = []
        self.write_names: List[str] = []
        self.side_effect_calls: List[str] = []
        self.self_state_writes = 0

    def visit_Global(self, node: ast.Global) -> None:
        self.global_declared.update(node.names)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Store):
            self.local_defs.add(node.id)
            self.write_names.append(node.id)
        elif isinstance(node.ctx, ast.Load):
            self.read_names.append(node.id)
        self.generic_visit(node)

    def visit_arguments(self, node: ast.arguments) -> None:
        for arg in list(node.args) + list(node.posonlyargs) + list(node.kwonlyargs):
            self.local_defs.add(arg.arg)
        if node.vararg:
            self.local_defs.add(node.vararg.arg)
        if node.kwarg:
            self.local_defs.add(node.kwarg.arg)
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name):
                if target.value.id in {"self", "cls"}:
                    self.self_state_writes += 1
            self.local_defs.update(extract_target_names(target))
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        if isinstance(node.target, ast.Attribute) and isinstance(node.target.value, ast.Name):
            if node.target.value.id in {"self", "cls"}:
                self.self_state_writes += 1
        self.local_defs.update(extract_target_names(node.target))
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self.local_defs.update(extract_target_names(node.target))
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        name = called_name(node)
        if (
            name in SIDE_EFFECT_CALLS
            or name.startswith("os.")
            or name.startswith("pathlib.")
            or ".write" in name
            or ".save" in name
            or name.startswith("subprocess.")
            or name.startswith("requests.")
        ):
            self.side_effect_calls.append(name)
        self.generic_visit(node)


def classify_function(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    module_globals: Set[str],
) -> FunctionFinding:
    analyzer = FunctionAnalyzer(module_globals)
    analyzer.visit(node)

    global_reads = sorted(
        name
        for name in set(analyzer.read_names)
        if (
            name in module_globals
            or name in analyzer.global_declared
        )
    )
    global_writes = sorted(
        name
        for name in set(analyzer.write_names)
        if (
            name in module_globals
            or name in analyzer.global_declared
        )
    )

    # Remove obvious local/builtin noise from global reads.
    global_reads = sorted(
        name
        for name in global_reads
        if name not in analyzer.local_defs and name not in BUILTIN_NAMES
    )

    if global_reads or global_writes:
        classification = "global_state_dependent"
    elif analyzer.self_state_writes > 0:
        classification = "object_state_mutating"
    elif analyzer.side_effect_calls:
        classification = "io_or_side_effecting"
    else:
        classification = "pure_candidate"

    end_lineno = getattr(node, "end_lineno", node.lineno)
    return FunctionFinding(
        name=node.name,
        lineno=node.lineno,
        end_lineno=end_lineno,
        kind="async_function" if isinstance(node, ast.AsyncFunctionDef) else "function",
        global_reads=global_reads,
        global_writes=global_writes,
        side_effect_calls=sorted(set(analyzer.side_effect_calls)),
        self_state_writes=analyzer.self_state_writes,
        classification=classification,
    )


def analyze_file(file_path: Path, code_root: Path) -> FileFinding:
    rel = file_path.relative_to(code_root).as_posix()
    source = file_path.read_text(encoding="utf-8", errors="ignore")
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return FileFinding(
            relative_path=rel,
            normalized_input_path=file_path.as_posix(),
            parse_error=str(exc),
            module_globals=[],
            functions=[],
        )

    module_globals = extract_module_globals(tree)
    findings: List[FunctionFinding] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            findings.append(classify_function(node, module_globals))

    findings.sort(key=lambda x: x.lineno)
    return FileFinding(
        relative_path=rel,
        normalized_input_path=file_path.as_posix(),
        parse_error=None,
        module_globals=sorted(module_globals),
        functions=findings,
    )


def stage_summary(files: List[FileFinding]) -> Dict[str, int]:
    counts = {
        "files": len(files),
        "files_with_parse_errors": 0,
        "functions_total": 0,
        "pure_candidate": 0,
        "global_state_dependent": 0,
        "object_state_mutating": 0,
        "io_or_side_effecting": 0,
    }
    for file_finding in files:
        if file_finding.parse_error:
            counts["files_with_parse_errors"] += 1
            continue
        for fn in file_finding.functions:
            counts["functions_total"] += 1
            counts[fn.classification] += 1
    return counts


def write_manifest(config: StageConfig, result: StageResult) -> Path:
    config.interpreted_code_dir.mkdir(parents=True, exist_ok=True)
    summary = stage_summary(result.files)

    payload = {
        "model": "SCORE/RM",
        "stage": "4_interpretation",
        "generated_on": date.today().isoformat(),
        "code_representation": "interpreted_function_manifest",
        "note": "FF handoff is represented as interpreted function classifications; source code is referenced, not duplicated.",
        "input_artifacts": {
            "code": str(config.stage3_code_dir),
            "metrics": str(config.stage3_metrics),
            "documentation": str(config.stage3_docs),
        },
        "summary": summary,
        "files": [
            {
                "relative_path": f.relative_path,
                "normalized_input_path": f.normalized_input_path,
                "parse_error": f.parse_error,
                "module_globals": f.module_globals,
                "ff_input_for_next_stage": f.relative_path,
                "functions": [
                    {
                        "name": fn.name,
                        "kind": fn.kind,
                        "lineno": fn.lineno,
                        "end_lineno": fn.end_lineno,
                        "classification": fn.classification,
                        "global_reads": fn.global_reads,
                        "global_writes": fn.global_writes,
                        "side_effect_calls": fn.side_effect_calls,
                        "self_state_writes": fn.self_state_writes,
                    }
                    for fn in f.functions
                ],
            }
            for f in result.files
        ],
    }

    manifest_path = config.interpreted_code_dir / "ff_code_manifest.json"
    manifest_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return manifest_path


def write_metrics(config: StageConfig, result: StageResult, manifest_path: Path) -> None:
    metrics_path = config.output_dir / "metrics.txt"
    summary = stage_summary(result.files)

    lines: List[str] = []
    lines.append("========== INTERPRETATION METRICATION OUTPUT (SCORE/RM) ==========")
    lines.append(f"Generated: {date.today().isoformat()}")
    lines.append("")
    lines.append("Stage Chaining:")
    lines.append(f"- Input code artifact: {config.stage3_code_dir}")
    lines.append(f"- Input metrics artifact: {config.stage3_metrics}")
    lines.append(f"- Input docs artifact: {config.stage3_docs}")
    lines.append(f"- Output FF/code manifest: {manifest_path}")
    lines.append("")
    lines.append("Function Interpretation Summary:")
    lines.append(f"- Files analyzed: {summary['files']}")
    lines.append(f"- Files with parse errors: {summary['files_with_parse_errors']}")
    lines.append(f"- Total functions: {summary['functions_total']}")
    lines.append(f"- Pure-function candidates: {summary['pure_candidate']}")
    lines.append(f"- Global-state-dependent functions: {summary['global_state_dependent']}")
    lines.append(f"- Object-state-mutating functions: {summary['object_state_mutating']}")
    lines.append(f"- IO/side-effecting functions: {summary['io_or_side_effecting']}")
    lines.append("")
    lines.append("Per-file non-pure counts:")
    lines.append("file | total_functions | non_pure | pure_candidates")

    rank_rows: List[Tuple[str, int, int, int]] = []
    for f in result.files:
        total = len(f.functions)
        pure = sum(1 for fn in f.functions if fn.classification == "pure_candidate")
        non_pure = total - pure
        rank_rows.append((f.relative_path, total, non_pure, pure))
    for file_path, total, non_pure, pure in sorted(rank_rows, key=lambda x: (x[2], x[1]), reverse=True):
        lines.append(f"{file_path} | {total} | {non_pure} | {pure}")

    metrics_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_documentation(config: StageConfig, result: StageResult, manifest_path: Path) -> None:
    docs_path = config.output_dir / "documentation.txt"
    lines: List[str] = []
    lines.append("Interpretation Stage Documentation (SCORE/RM)")
    lines.append("")
    lines.append("Layer chaining:")
    lines.append("- This stage consumes code + metrics + docs from Normalization (N-1).")
    lines.append(f"- (N-1)-FF code input: {config.stage3_code_dir}")
    lines.append(f"- (N-1)-MF metrics input: {config.stage3_metrics}")
    lines.append(f"- (N-1)-DF docs input: {config.stage3_docs}")
    lines.append(f"- (N)-FF output manifest: {manifest_path}")
    lines.append("")
    lines.append("Interpretation objective:")
    lines.append("- Convert normalized code into function-level behavioral meaning.")
    lines.append("- Mark functions as pure candidates vs state/side-effect dependent.")
    lines.append("- Prepare function-level units for Abstraction stage.")
    lines.append("")
    lines.append("Classification rules:")
    lines.append("- `global_state_dependent`: reads/writes module/global state.")
    lines.append("- `object_state_mutating`: writes `self`/`cls` attributes.")
    lines.append("- `io_or_side_effecting`: calls IO/OS/network side-effect APIs.")
    lines.append("- `pure_candidate`: no detected global dependency or side effect.")
    lines.append("")
    lines.append("Top non-pure files:")

    ranked: List[Tuple[str, int, List[FunctionFinding]]] = []
    for f in result.files:
        non_pure_fns = [fn for fn in f.functions if fn.classification != "pure_candidate"]
        ranked.append((f.relative_path, len(non_pure_fns), non_pure_fns))
    ranked.sort(key=lambda x: x[1], reverse=True)

    for file_path, count, non_pure_fns in ranked[:15]:
        lines.append(f"- {file_path}: {count} non-pure functions")
        for fn in non_pure_fns[:5]:
            reasons: List[str] = []
            if fn.global_reads or fn.global_writes:
                reasons.append("global-state")
            if fn.self_state_writes:
                reasons.append("self-mutation")
            if fn.side_effect_calls:
                reasons.append("side-effects")
            reason_text = ", ".join(reasons) if reasons else fn.classification
            lines.append(f"  - {fn.name} (line {fn.lineno}): {reason_text}")

    docs_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_interpretation(config: StageConfig) -> None:
    if not config.stage3_code_dir.exists():
        raise FileNotFoundError(
            f"Normalization code artifact not found: {config.stage3_code_dir}\n"
            "Run stage 3 first."
        )
    config.output_dir.mkdir(parents=True, exist_ok=True)
    config.interpreted_code_dir.mkdir(parents=True, exist_ok=True)

    files = [analyze_file(path, config.stage3_code_dir) for path in iter_python_files(config.stage3_code_dir)]
    result = StageResult(files=files)

    manifest_path = write_manifest(config, result)
    write_metrics(config, result, manifest_path)
    write_documentation(config, result, manifest_path)

    summary = stage_summary(files)
    print("Interpretation stage complete.")
    print(f"- Files analyzed: {summary['files']}")
    print(f"- Total functions interpreted: {summary['functions_total']}")
    print(f"- Pure candidates: {summary['pure_candidate']}")
    print(f"- Non-pure functions: {summary['functions_total'] - summary['pure_candidate']}")


def parse_args() -> argparse.Namespace:
    default_project_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(
        description="Run SCORE/RM Interpretation stage from Normalization artifacts."
    )
    parser.add_argument(
        "--project-root",
        default=str(default_project_root),
        help="Project root for resolving relative paths.",
    )
    parser.add_argument(
        "--stage3-code-dir",
        default="reengineering_outputs/3_normalization/normalized_code",
        help="Input normalized code directory from stage 3.",
    )
    parser.add_argument(
        "--stage3-metrics",
        default="reengineering_outputs/3_normalization/metrics.txt",
        help="Input metrics artifact from stage 3.",
    )
    parser.add_argument(
        "--stage3-docs",
        default="reengineering_outputs/3_normalization/documentation.txt",
        help="Input documentation artifact from stage 3.",
    )
    parser.add_argument(
        "--output-dir",
        default="reengineering_outputs/4_interpretation",
        help="Output directory for stage 4 artifacts.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    project_root = Path(args.project_root).resolve()
    config = StageConfig(
        project_root=project_root,
        stage3_code_dir=resolve_path(Path(args.stage3_code_dir), project_root),
        stage3_metrics=resolve_path(Path(args.stage3_metrics), project_root),
        stage3_docs=resolve_path(Path(args.stage3_docs), project_root),
        output_dir=resolve_path(Path(args.output_dir), project_root),
    )
    run_interpretation(config)


if __name__ == "__main__":
    main()
