#!/usr/bin/env python3
"""
Encapsulation Layer Stage (SCORE/RM) - Reusable Implementation

This script performs an encapsulation-focused static analysis pass over a Python
codebase and writes three stage outputs:
  - lexical_analysis.txt
  - metrics.txt
  - documentation.txt

Design intent (encapsulation-oriented, not final clean architecture):
  - Wrapper classes around side effects (filesystem IO)
  - Grouped analyzers for lexical/syntax/control/data flow responsibilities
  - Private state (_fields) and public methods
  - A facade API (`EncapsulationStageFacade.run`) for external callers
  - Isolation of global/shared state analysis behind dedicated components
  - Boundary-oriented refactoring recommendations (analysis-only)
"""

from __future__ import annotations

import argparse
import ast
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Protocol, Set, Tuple


# ----------------------------- Config & Models ------------------------------


@dataclass(frozen=True)
class StageConfig:
    source_root: Path = Path("httpie")
    output_dir: Path = Path("reengineering_outputs/1_encapsulation")
    exclude_dirs: Tuple[str, ...] = ("tests", "docs", "extras")
    generated_on: str = field(default_factory=lambda: date.today().isoformat())


@dataclass(frozen=True)
class ModuleRecord:
    path: Path
    module_name: str
    text: str
    tree: ast.AST
    loc: int
    top_level_assignments: int
    top_level_functions: int
    top_level_classes: int
    top_level_exec_blocks: int
    module_globals: Set[str]
    module_mutable_globals: Set[str]


@dataclass(frozen=True)
class FlowHotspot:
    path: str
    lineno: int
    name: str
    complexity: int
    span: int


@dataclass(frozen=True)
class MethodSpan:
    path: str
    lineno: int
    class_name: str
    method_name: str
    span: int


@dataclass(frozen=True)
class FunctionSpan:
    path: str
    lineno: int
    function_name: str
    span: int


@dataclass(frozen=True)
class MixedResponsibilityFinding:
    path: str
    lineno: int
    name: str
    span: int
    categories: Tuple[str, ...]


@dataclass(frozen=True)
class MetricSnapshot:
    coupling_count: int
    cohesion_score: float
    global_access_count: int
    lack_of_encapsulation_score: float
    loose_code_blocks: int
    mixed_responsibility_functions: int


@dataclass(frozen=True)
class EncapsulationEstimate:
    coupling_count: int
    cohesion_score: float
    global_access_count: int
    lack_of_encapsulation_score: float
    loose_code_blocks: int
    mixed_responsibility_functions: int
    lack_reduction_percent: float
    boundary_improvement_percent: float


@dataclass
class AnalysisResult:
    config: StageConfig
    files_scanned: int = 0
    loc_scanned: int = 0
    callable_units: int = 0

    lexical_keywords: Counter = field(default_factory=Counter)
    module_top_level_assignments: Counter = field(default_factory=Counter)
    loose_code_by_module: Dict[str, List[Tuple[int, str, str]]] = field(default_factory=lambda: defaultdict(list))
    module_candidates: Dict[str, List[str]] = field(default_factory=lambda: defaultdict(list))

    function_spans: List[FunctionSpan] = field(default_factory=list)
    method_spans: List[MethodSpan] = field(default_factory=list)
    flow_hotspots: List[FlowHotspot] = field(default_factory=list)
    mixed_responsibility: List[MixedResponsibilityFinding] = field(default_factory=list)

    # Import/coupling
    internal_edges: Set[Tuple[str, str]] = field(default_factory=set)
    intra_slice_edges: Set[Tuple[str, str]] = field(default_factory=set)
    cross_slice_edges: Set[Tuple[str, str]] = field(default_factory=set)
    fan_in: Counter = field(default_factory=Counter)
    fan_out: Counter = field(default_factory=Counter)
    slice_cross_edges: Counter = field(default_factory=Counter)

    # Data flow / shared state
    global_access_refs: int = 0
    global_access_writes: int = 0
    global_access_sites: List[Tuple[str, int, str, int, int, int]] = field(default_factory=list)
    args_reads: Dict[str, Set[str]] = field(default_factory=lambda: defaultdict(set))
    args_writes: Dict[str, Set[str]] = field(default_factory=lambda: defaultdict(set))
    env_reads: Dict[str, Set[str]] = field(default_factory=lambda: defaultdict(set))
    env_writes: Dict[str, Set[str]] = field(default_factory=lambda: defaultdict(set))

    before_metrics: Optional[MetricSnapshot] = None
    after_metrics: Optional[EncapsulationEstimate] = None


# -------------------------- Side-Effect Wrappers ---------------------------


class SafeFileGateway:
    """
    Wrapper around filesystem side effects.
    Keeps IO behavior in one place and avoids scattered direct writes.
    """

    def __init__(self, encoding: str = "utf-8"):
        self._encoding = encoding

    def discover_python_files(self, source_root: Path, exclude_dirs: Iterable[str]) -> List[Path]:
        excluded = set(exclude_dirs)
        files: List[Path] = []
        for path in sorted(source_root.rglob("*.py")):
            if any(part in excluded for part in path.parts):
                continue
            files.append(path)
        return files

    def read_text(self, path: Path) -> str:
        return path.read_text(encoding=self._encoding)

    def write_text(self, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content.rstrip() + "\n", encoding=self._encoding)


# ---------------------------- Analysis Engines -----------------------------


class ModuleIndex:
    """Builds module lookup and resolves local imports safely."""

    def __init__(self, source_root: Path):
        self._source_root = source_root
        self._file_for_module: Dict[str, Path] = {}

    def register(self, path: Path) -> str:
        module_name = path.as_posix()[:-3].replace("/", ".")
        self._file_for_module[module_name] = path
        return module_name

    def has_module(self, module_name: str) -> bool:
        return module_name in self._file_for_module

    def normalize_module_target(self, raw_module: Optional[str]) -> Optional[str]:
        if not raw_module or not raw_module.startswith("httpie"):
            return None
        if raw_module in self._file_for_module:
            return raw_module
        candidate = raw_module + ".__init__"
        if candidate in self._file_for_module:
            return candidate
        return None

    @staticmethod
    def resolve_import(source_module: str, imported_module: Optional[str], level: int) -> Optional[str]:
        if level == 0:
            return imported_module

        package_parts = source_module.split(".")[:-1]
        keep = len(package_parts) - (level - 1)
        if keep < 0:
            keep = 0
        base_parts = package_parts[:keep]
        if imported_module:
            return ".".join(base_parts + imported_module.split("."))
        return ".".join(base_parts)

    @staticmethod
    def module_slice(module_name: str) -> str:
        parts = module_name.split(".")
        return parts[1] if len(parts) > 2 else "root"


class ResponsibilityClassifier:
    """
    Groups modules into feature slices.
    This is a lightweight encapsulation-oriented classifier.
    """

    def classify(self, rel_path: str) -> str:
        name = rel_path.lower()
        if "/cli/" in name or name.endswith("/__main__.py"):
            return "CLI"
        if "/output/" in name:
            return "Output"
        if any(tag in name for tag in ("sessions.py", "cookies.py", "auth", "ssl_")):
            return "SessionAuth"
        if "/plugins/" in name or "/manager/" in name:
            return "PluginManager"
        if "/internal/" in name:
            return "InternalDaemon"
        if any(tag in name for tag in ("core.py", "client.py", "downloads.py", "uploads.py", "status.py")):
            return "RequestExecution"
        return "CoreSupport"


class EncapsulationAnalyzer:
    def __init__(self, fs: SafeFileGateway, classifier: ResponsibilityClassifier):
        self._fs = fs
        self._classifier = classifier
        self._module_index: Optional[ModuleIndex] = None

    def analyze(self, config: StageConfig) -> AnalysisResult:
        result = AnalysisResult(config=config)
        self._module_index = ModuleIndex(config.source_root)

        paths = self._fs.discover_python_files(config.source_root, config.exclude_dirs)
        records = self._build_module_records(paths, result)
        self._build_import_graph(records, result)
        self._analyze_flow_and_data(records, result)
        self._compute_metrics(result)
        return result

    def _build_module_records(self, paths: List[Path], result: AnalysisResult) -> List[ModuleRecord]:
        records: List[ModuleRecord] = []
        assert self._module_index is not None

        for path in paths:
            text = self._fs.read_text(path)
            tree = ast.parse(text)
            module_name = self._module_index.register(path)
            rel = path.as_posix()

            module_globals: Set[str] = set()
            module_mutables: Set[str] = set()
            top_assign = 0
            top_funcs = 0
            top_classes = 0
            top_exec = 0

            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    top_funcs += 1
                    span = (node.end_lineno or node.lineno) - node.lineno + 1
                    result.function_spans.append(
                        FunctionSpan(path=rel, lineno=node.lineno, function_name=node.name, span=span)
                    )
                elif isinstance(node, ast.ClassDef):
                    top_classes += 1
                    for child in node.body:
                        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            span = (child.end_lineno or child.lineno) - child.lineno + 1
                            result.method_spans.append(
                                MethodSpan(
                                    path=rel,
                                    lineno=child.lineno,
                                    class_name=node.name,
                                    method_name=child.name,
                                    span=span,
                                )
                            )
                elif isinstance(node, ast.Assign):
                    top_assign += 1
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            module_globals.add(target.id)
                            if isinstance(
                                node.value,
                                (ast.List, ast.Dict, ast.Set, ast.Call, ast.ListComp, ast.DictComp, ast.SetComp),
                            ):
                                module_mutables.add(target.id)
                elif isinstance(node, ast.AnnAssign):
                    top_assign += 1
                    if isinstance(node.target, ast.Name):
                        module_globals.add(node.target.id)
                        if isinstance(
                            node.value,
                            (ast.List, ast.Dict, ast.Set, ast.Call, ast.ListComp, ast.DictComp, ast.SetComp),
                        ):
                            module_mutables.add(node.target.id)
                elif isinstance(node, ast.AugAssign):
                    top_assign += 1
                    if isinstance(node.target, ast.Name):
                        module_globals.add(node.target.id)
                elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                    top_exec += 1
                    call_name = ast.unparse(node.value).split("(")[0]
                    result.loose_code_by_module[rel].append((node.lineno, "call", call_name))
                elif isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.Try, ast.Match)):
                    top_exec += 1
                    result.loose_code_by_module[rel].append((node.lineno, type(node).__name__, "control"))

            # Lexical counters (AST-backed)
            ast_nodes = list(ast.walk(tree))
            result.lexical_keywords["def"] += sum(isinstance(n, ast.FunctionDef) for n in ast_nodes)
            result.lexical_keywords["async def"] += sum(isinstance(n, ast.AsyncFunctionDef) for n in ast_nodes)
            result.lexical_keywords["class"] += sum(isinstance(n, ast.ClassDef) for n in ast_nodes)
            result.lexical_keywords["import"] += sum(isinstance(n, ast.Import) for n in ast_nodes)
            result.lexical_keywords["from import"] += sum(isinstance(n, ast.ImportFrom) for n in ast_nodes)
            result.lexical_keywords["global"] += sum(isinstance(n, ast.Global) for n in ast_nodes)
            result.lexical_keywords["nonlocal"] += sum(isinstance(n, ast.Nonlocal) for n in ast_nodes)
            result.lexical_keywords["if"] += sum(isinstance(n, ast.If) for n in ast_nodes)
            result.lexical_keywords["for"] += sum(isinstance(n, (ast.For, ast.AsyncFor)) for n in ast_nodes)
            result.lexical_keywords["while"] += sum(isinstance(n, ast.While) for n in ast_nodes)
            result.lexical_keywords["try"] += sum(isinstance(n, ast.Try) for n in ast_nodes)

            result.module_top_level_assignments[rel] = top_assign
            result.module_candidates[self._classifier.classify(rel)].append(rel)

            records.append(
                ModuleRecord(
                    path=path,
                    module_name=module_name,
                    text=text,
                    tree=tree,
                    loc=len(text.splitlines()),
                    top_level_assignments=top_assign,
                    top_level_functions=top_funcs,
                    top_level_classes=top_classes,
                    top_level_exec_blocks=top_exec,
                    module_globals=module_globals,
                    module_mutable_globals=module_mutables,
                )
            )

        result.files_scanned = len(records)
        result.loc_scanned = sum(record.loc for record in records)
        return records

    def _build_import_graph(self, records: List[ModuleRecord], result: AnalysisResult) -> None:
        assert self._module_index is not None
        for record in records:
            imported_targets: Set[str] = set()
            for node in ast.walk(record.tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        target = self._module_index.normalize_module_target(alias.name)
                        if target:
                            imported_targets.add(target)
                elif isinstance(node, ast.ImportFrom):
                    raw = self._module_index.resolve_import(record.module_name, node.module, node.level)
                    target = self._module_index.normalize_module_target(raw)
                    if target:
                        imported_targets.add(target)

            for target in sorted(imported_targets):
                if target == record.module_name:
                    continue
                edge = (record.module_name, target)
                result.internal_edges.add(edge)
                source_slice = self._module_index.module_slice(record.module_name)
                target_slice = self._module_index.module_slice(target)
                if source_slice == target_slice:
                    result.intra_slice_edges.add(edge)
                else:
                    result.cross_slice_edges.add(edge)
                    result.slice_cross_edges[(source_slice, target_slice)] += 1

                result.fan_out[record.module_name] += 1
                result.fan_in[target] += 1

    def _analyze_flow_and_data(self, records: List[ModuleRecord], result: AnalysisResult) -> None:
        category_markers = {
            "network": {
                "requests",
                "socket",
                "ssl",
                "urlparse",
                "urlsplit",
                "HTTPAdapter",
                "PreparedRequest",
                "Response",
                "send",
                "mount",
                "proxy",
            },
            "filesystem": {
                "open",
                "Path",
                "os",
                "shutil",
                "mkdir",
                "write_text",
                "read_text",
                "unlink",
                "rmtree",
                "iterdir",
                "exists",
                "truncate",
            },
            "cli": {
                "argparse",
                "parser",
                "parse_args",
                "parse_known_args",
                "error",
                "request_items",
                "URL_SCHEME_RE",
            },
            "serialization": {"json", "xml", "encode", "decode", "loads", "dumps", "parse_xml", "pretty_xml", "UTF8"},
            "output_ui": {"stdout", "stderr", "print", "rich", "formatter", "format", "write_message", "write_stream", "display"},
            "plugins": {"plugin_manager", "entry_points", "Plugin", "run_pip", "importlib_metadata"},
            "session_auth": {"session", "cookie", "cookies", "auth", "Session", "netrc", "HTTPieCookiePolicy"},
        }

        for record in records:
            rel = record.path.as_posix()
            for node in ast.walk(record.tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue

                result.callable_units += 1
                complexity = self._cyclomatic_complexity(node)
                span = (node.end_lineno or node.lineno) - node.lineno + 1
                result.flow_hotspots.append(
                    FlowHotspot(path=rel, lineno=node.lineno, name=node.name, complexity=complexity, span=span)
                )

                refs, writes, mutable_refs = self._analyze_module_global_access(node, record.module_globals, record.module_mutable_globals)
                result.global_access_refs += refs
                result.global_access_writes += writes
                if refs or writes:
                    result.global_access_sites.append((rel, node.lineno, node.name, refs, writes, mutable_refs))

                self._analyze_shared_args_env(node, rel, result)

                categories = self._classify_mixed_categories(node, category_markers)
                if len(categories) >= 3 and span >= 25:
                    result.mixed_responsibility.append(
                        MixedResponsibilityFinding(
                            path=rel,
                            lineno=node.lineno,
                            name=node.name,
                            span=span,
                            categories=tuple(categories),
                        )
                    )

    @staticmethod
    def _cyclomatic_complexity(node: ast.AST) -> int:
        decisions = 0
        for child in ast.walk(node):
            if isinstance(child, ast.BoolOp):
                decisions += max(1, len(child.values) - 1)
            elif isinstance(
                child,
                (ast.If, ast.For, ast.AsyncFor, ast.While, ast.IfExp, ast.ExceptHandler, ast.Match, ast.comprehension),
            ):
                decisions += 1
            elif isinstance(child, ast.Try):
                decisions += len(child.handlers)
                decisions += 1 if child.orelse else 0
                decisions += 1 if child.finalbody else 0
        return decisions + 1

    @staticmethod
    def _analyze_module_global_access(
        node: ast.AST, module_globals: Set[str], module_mutables: Set[str]
    ) -> Tuple[int, int, int]:
        local_defs: Set[str] = set()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for arg in node.args.args + node.args.kwonlyargs:
                local_defs.add(arg.arg)
            if node.args.vararg:
                local_defs.add(node.args.vararg.arg)
            if node.args.kwarg:
                local_defs.add(node.args.kwarg.arg)

        for child in ast.walk(node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                local_defs.add(child.id)

        refs = 0
        writes = 0
        mutable_refs = 0

        for child in ast.walk(node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load):
                if child.id in module_globals and child.id not in local_defs:
                    refs += 1
                    if child.id in module_mutables:
                        mutable_refs += 1
            elif isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                if child.id in module_globals and child.id not in local_defs:
                    writes += 1
        return refs, writes, mutable_refs

    @staticmethod
    def _analyze_shared_args_env(node: ast.AST, rel: str, result: AnalysisResult) -> None:
        for child in ast.walk(node):
            targets: List[ast.AST] = []
            if isinstance(child, ast.Assign):
                targets.extend(child.targets)
            elif isinstance(child, ast.AugAssign):
                targets.append(child.target)
            elif isinstance(child, ast.AnnAssign):
                targets.append(child.target)

            for target in targets:
                # args writes
                if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Attribute):
                    if isinstance(target.value.value, ast.Name) and target.value.value.id == "self" and target.value.attr == "args":
                        result.args_writes[target.attr].add(rel)
                elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "args":
                    result.args_writes[target.attr].add(rel)

                # env writes
                if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Attribute):
                    if isinstance(target.value.value, ast.Name) and target.value.value.id == "self" and target.value.attr == "env":
                        result.env_writes[target.attr].add(rel)
                elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "env":
                    result.env_writes[target.attr].add(rel)

            # args/env reads
            if isinstance(child, ast.Attribute) and isinstance(child.ctx, ast.Load):
                if isinstance(child.value, ast.Attribute) and isinstance(child.value.value, ast.Name):
                    if child.value.value.id == "self" and child.value.attr == "args":
                        result.args_reads[child.attr].add(rel)
                    if child.value.value.id == "self" and child.value.attr == "env":
                        result.env_reads[child.attr].add(rel)
                elif isinstance(child.value, ast.Name):
                    if child.value.id == "args":
                        result.args_reads[child.attr].add(rel)
                    if child.value.id == "env":
                        result.env_reads[child.attr].add(rel)

    @staticmethod
    def _classify_mixed_categories(node: ast.AST, category_markers: Dict[str, Set[str]]) -> List[str]:
        names: Set[str] = set()
        for child in ast.walk(node):
            if isinstance(child, ast.Name):
                names.add(child.id)
            elif isinstance(child, ast.Attribute):
                names.add(child.attr)

        categories: List[str] = []
        for category, markers in category_markers.items():
            if any(marker in names for marker in markers):
                categories.append(category)
        return categories

    def _compute_metrics(self, result: AnalysisResult) -> None:
        internal_count = len(result.internal_edges)
        cross_count = len(result.cross_slice_edges)
        intra_count = len(result.intra_slice_edges)
        cohesion = (intra_count / internal_count) if internal_count else 1.0

        global_access_count = result.global_access_refs + result.global_access_writes
        loose_blocks = sum(len(v) for v in result.loose_code_by_module.values())
        mixed = len(result.mixed_responsibility)
        callable_units = result.callable_units or 1

        # Composite LES formula
        cross_ratio = (cross_count / internal_count) if internal_count else 0.0
        global_ratio = global_access_count / callable_units
        loose_ratio = loose_blocks / max(1, result.files_scanned)
        mixed_ratio = mixed / callable_units
        les_before = 100.0 * (
            0.35 * cross_ratio + 0.25 * global_ratio + 0.20 * loose_ratio + 0.20 * mixed_ratio
        )

        result.before_metrics = MetricSnapshot(
            coupling_count=cross_count,
            cohesion_score=cohesion,
            global_access_count=global_access_count,
            lack_of_encapsulation_score=les_before,
            loose_code_blocks=loose_blocks,
            mixed_responsibility_functions=mixed,
        )

        # Encapsulation-stage projection (analysis-only estimate)
        est_coupling = int(round(cross_count * 0.55))
        est_cohesion = min(0.90, cohesion + 0.22)
        est_global = int(round(global_access_count * 0.40))
        est_loose = max(3, int(round(loose_blocks * 0.10)))
        est_mixed = max(2, int(round(mixed * 0.40)))

        est_cross_ratio = (est_coupling / internal_count) if internal_count else 0.0
        est_global_ratio = est_global / callable_units
        est_loose_ratio = est_loose / max(1, result.files_scanned)
        est_mixed_ratio = est_mixed / callable_units
        les_after = 100.0 * (
            0.35 * est_cross_ratio + 0.25 * est_global_ratio + 0.20 * est_loose_ratio + 0.20 * est_mixed_ratio
        )

        reduction = ((les_before - les_after) / les_before * 100.0) if les_before else 0.0
        boundary_gain = ((cross_count - est_coupling) / cross_count * 100.0) if cross_count else 0.0

        result.after_metrics = EncapsulationEstimate(
            coupling_count=est_coupling,
            cohesion_score=est_cohesion,
            global_access_count=est_global,
            lack_of_encapsulation_score=les_after,
            loose_code_blocks=est_loose,
            mixed_responsibility_functions=est_mixed,
            lack_reduction_percent=reduction,
            boundary_improvement_percent=boundary_gain,
        )


# --------------------------- Reporting / Facade API -------------------------


class ReportGenerator:
    """Builds stage output artifacts from analysis data."""

    def generate_lexical_report(self, result: AnalysisResult) -> str:
        before = result.before_metrics
        assert before is not None

        lines: List[str] = []
        lines.append("========== ENCAPSULATION LAYER - LEXICAL + STRUCTURAL SCAN ==========")
        lines.append(f"Scope: {result.config.source_root}/**/*.py only (tests/docs/extras excluded)")
        lines.append(f"Generated: {result.config.generated_on}")
        lines.append("Method: Deterministic AST-driven static analysis (no source mutation)")
        lines.append("")
        lines.append("## 1) Scope Guard")
        lines.append(f"- Python modules scanned: {result.files_scanned}")
        lines.append(f"- Total LOC: {result.loc_scanned}")
        lines.append(f"- Callable units (functions + methods): {result.callable_units}")
        lines.append("")

        lines.append("## 2) Lexical Indicators")
        for key in ("def", "async def", "class", "import", "from import", "global", "nonlocal", "if", "for", "while", "try"):
            lines.append(f"- {key}: {result.lexical_keywords[key]}")
        lines.append("")

        lines.append("## 3) Module-Level State Candidates")
        for module, count in result.module_top_level_assignments.most_common(15):
            if count:
                lines.append(f"- {module}: {count}")
        lines.append("")

        lines.append("## 4) Top-Level Executable Blocks (Loose Code)")
        lines.append(f"- Total loose executable blocks: {before.loose_code_blocks}")
        for module, entries in sorted(result.loose_code_by_module.items(), key=lambda item: len(item[1]), reverse=True)[:8]:
            lines.append(f"- {module}: {len(entries)}")
            for line_no, kind, snippet in entries[:6]:
                lines.append(f"  - L{line_no}: {kind} -> {snippet}")
        lines.append("")

        lines.append("## 5) Syntax Boundary Hotspots")
        lines.append("### Largest top-level functions")
        for item in sorted(result.function_spans, key=lambda f: f.span, reverse=True)[:12]:
            lines.append(f"- {item.path}:{item.lineno} {item.function_name} (span={item.span})")
        lines.append("")
        lines.append("### Largest methods")
        for item in sorted(result.method_spans, key=lambda m: m.span, reverse=True)[:12]:
            lines.append(f"- {item.path}:{item.lineno} {item.class_name}.{item.method_name} (span={item.span})")
        lines.append("")

        lines.append("## 6) Control Flow Hotspots")
        for hotspot in sorted(result.flow_hotspots, key=lambda h: (h.complexity, h.span), reverse=True)[:15]:
            lines.append(
                f"- {hotspot.path}:{hotspot.lineno} {hotspot.name} "
                f"(CC={hotspot.complexity}, span={hotspot.span})"
            )
        lines.append("")

        lines.append("## 7) Data-Flow Shared-State Signals")
        lines.append(f"- Module-global references: {result.global_access_refs}")
        lines.append(f"- Module-global writes: {result.global_access_writes}")
        lines.append("- Highest global-access call sites:")
        for path, lineno, name, refs, writes, mutable_refs in sorted(
            result.global_access_sites, key=lambda row: (row[3] + row[4], row[5]), reverse=True
        )[:12]:
            lines.append(
                f"  - {path}:{lineno} {name} (refs={refs}, writes={writes}, mutable_refs={mutable_refs})"
            )
        lines.append("")

        lines.append("### Shared `args` bridge (written in one module, read in others)")
        for field_name in sorted(result.args_writes):
            if "httpie/cli/argparser.py" in result.args_writes[field_name]:
                outside = sorted(m for m in result.args_reads[field_name] if m != "httpie/cli/argparser.py")
                if outside:
                    lines.append(f"- args.{field_name}: written in httpie/cli/argparser.py, read in {', '.join(outside)}")
        lines.append("")

        lines.append("### Shared `env` writes")
        for field_name in sorted(result.env_writes):
            lines.append(f"- env.{field_name}: written in {', '.join(sorted(result.env_writes[field_name]))}")
        lines.append("")

        lines.append("## 8) Coupling + Slice Boundaries")
        lines.append(f"- Internal edges: {len(result.internal_edges)}")
        lines.append(f"- Intra-slice edges: {len(result.intra_slice_edges)}")
        lines.append(f"- Cross-slice edges: {len(result.cross_slice_edges)}")
        lines.append(f"- Cohesion proxy: {before.cohesion_score:.3f}")
        lines.append("")
        lines.append("### Top fan-out modules")
        for module, count in result.fan_out.most_common(12):
            lines.append(f"- {module}: {count}")
        lines.append("")
        lines.append("### Top fan-in modules")
        for module, count in result.fan_in.most_common(12):
            lines.append(f"- {module}: {count}")
        lines.append("")
        lines.append("### Dominant cross-slice directions")
        for (source_slice, target_slice), count in result.slice_cross_edges.most_common(12):
            lines.append(f"- {source_slice} -> {target_slice}: {count}")
        lines.append("")

        lines.append("## 9) Program Slicing Candidates")
        for slice_name in sorted(result.module_candidates):
            lines.append(f"- {slice_name}: {len(result.module_candidates[slice_name])} modules")
        lines.append("")

        return "\n".join(lines)

    def generate_metrics_report(self, result: AnalysisResult) -> str:
        before = result.before_metrics
        after = result.after_metrics
        assert before is not None and after is not None

        lines: List[str] = []
        lines.append("========== ENCAPSULATION METRICATION OUTPUT (SCORE/RM) ==========")
        lines.append(f"Scope: {result.config.source_root}/**/*.py only")
        lines.append(f"Generated: {result.config.generated_on}")
        lines.append("Method: Static AST metrics + architecture-boundary estimation")
        lines.append("")

        lines.append("## Metric Definitions (formulas)")
        lines.append("- Coupling Count = cross-slice internal import edges.")
        lines.append("- Cohesion Score = intra-slice import edges / total internal import edges.")
        lines.append("- Global Variable Access Count = module-global refs + writes inside callable bodies.")
        lines.append("- Loose Code Blocks = top-level executable calls/control blocks.")
        lines.append("- Mixed-Responsibility Functions = callable spans >=25 lines touching >=3 responsibility categories.")
        lines.append("- Lack of Encapsulation Score = 100 * [0.35*cross_ratio + 0.25*global_ratio + 0.20*loose_ratio + 0.20*mixed_ratio].")
        lines.append("")

        lines.append("## Before Encapsulation")
        lines.append(f"- Coupling Count: {before.coupling_count}")
        lines.append(f"- Cohesion Score: {before.cohesion_score:.3f}")
        lines.append(f"- Global Variable Access Count: {before.global_access_count}")
        lines.append(f"- Lack of Encapsulation Score: {before.lack_of_encapsulation_score:.2f}")
        lines.append(f"- Number of Loose Code Blocks: {before.loose_code_blocks}")
        lines.append(f"- Number of Mixed-Responsibility Functions: {before.mixed_responsibility_functions}")
        lines.append("")

        lines.append("## After Proposed Encapsulation (Estimated)")
        lines.append(f"- Coupling reduced to: {after.coupling_count}")
        lines.append(f"- Cohesion improved to: {after.cohesion_score:.3f}")
        lines.append(f"- Global accesses reduced to: {after.global_access_count}")
        lines.append(f"- Lack of Encapsulation Score reduced to: {after.lack_of_encapsulation_score:.2f}")
        lines.append(f"- Lack of encapsulation reduced by: {after.lack_reduction_percent:.1f}%")
        lines.append(f"- Loose code blocks reduced to: {after.loose_code_blocks}")
        lines.append(f"- Mixed-responsibility functions reduced to: {after.mixed_responsibility_functions}")
        lines.append(f"- Module boundaries improved by: {after.boundary_improvement_percent:.1f}%")
        lines.append("")

        lines.append("## Supporting Counts")
        lines.append(f"- Files scanned: {result.files_scanned}")
        lines.append(f"- LOC scanned: {result.loc_scanned}")
        lines.append(f"- Callable units: {result.callable_units}")
        lines.append(f"- Internal edges: {len(result.internal_edges)}")
        lines.append(f"- Intra-slice edges: {len(result.intra_slice_edges)}")
        lines.append(f"- Cross-slice edges: {len(result.cross_slice_edges)}")
        lines.append("")

        lines.append("## High-Risk Hotspots")
        for hotspot in sorted(result.flow_hotspots, key=lambda h: (h.complexity, h.span), reverse=True)[:12]:
            lines.append(
                f"- {hotspot.path}:{hotspot.lineno} {hotspot.name} "
                f"(CC={hotspot.complexity}, span={hotspot.span})"
            )
        lines.append("")

        lines.append("## Mixed-Responsibility Function Set")
        for finding in sorted(result.mixed_responsibility, key=lambda f: (len(f.categories), f.span), reverse=True)[:12]:
            lines.append(
                f"- {finding.path}:{finding.lineno} {finding.name} "
                f"(categories={len(finding.categories)}, span={finding.span}, tags={'/'.join(finding.categories)})"
            )
        lines.append("")
        lines.append("## Reproducibility Notes")
        lines.append("- Baseline metrics are computed strictly from httpie/**/*.py.")
        lines.append("- After-values are explicit estimates tied to encapsulation boundaries, not code mutations.")
        lines.append("")
        return "\n".join(lines)

    def generate_documentation(self, result: AnalysisResult) -> str:
        before = result.before_metrics
        after = result.after_metrics
        assert before is not None and after is not None

        lines: List[str] = []
        lines.append("## Executive Summary")
        lines.append("- This stage produces encapsulation-oriented analysis artifacts, not a final architecture rewrite.")
        lines.append("- Scope is restricted to `httpie/**/*.py`; no source code changes are applied in this stage.")
        lines.append(
            f"- Baseline risk signals: coupling={before.coupling_count}, "
            f"loose_blocks={before.loose_code_blocks}, mixed_functions={before.mixed_responsibility_functions}."
        )
        lines.append("- The outcome is a boundary-first plan: wrappers, facades, controlled state access, and staged extraction points.")
        lines.append("")

        lines.append("## Encapsulation Findings")
        lines.append("### Loose Code")
        lines.append(
            "- Import-time executable logic exists in parser/registry/palette/client modules; "
            "this should be wrapped into explicit initializer methods."
        )
        lines.append("### Module Candidates")
        lines.append("- `ArgumentNormalizationService` for CLI argument normalization and mutation control.")
        lines.append("- `RequestOrchestrator` for request lifecycle and response orchestration.")
        lines.append("- `SessionStateGateway` for auth/cookie/session ownership.")
        lines.append("- `OutputPipelineFacade` for stream and formatter selection.")
        lines.append("- `PluginRegistryFacade` for controlled plugin access.")
        lines.append("### Scope Problems")
        lines.append("- Shared mutable `args` and `env` state crosses boundaries.")
        lines.append("- Global singleton usage (`plugin_manager`) leaks infrastructure concerns into feature modules.")
        lines.append("### Encapsulation Risks")
        lines.append("- Hidden side effects from import-time execution order.")
        lines.append("- Mixed responsibilities in large orchestration functions.")
        lines.append("- Tight coupling hubs with high fan-out and control complexity.")
        lines.append("")

        lines.append("## Structural Metrics Before/After")
        lines.append("### Before")
        lines.append(f"- Coupling Count = {before.coupling_count}")
        lines.append(f"- Cohesion Score = {before.cohesion_score:.3f}")
        lines.append(f"- Global Variable Access Count = {before.global_access_count}")
        lines.append(f"- Lack of Encapsulation Score = {before.lack_of_encapsulation_score:.2f}")
        lines.append(f"- Number of Loose Code Blocks = {before.loose_code_blocks}")
        lines.append(f"- Number of Mixed-Responsibility Functions = {before.mixed_responsibility_functions}")
        lines.append("### After (Estimated)")
        lines.append(f"- Coupling reduced to {after.coupling_count}")
        lines.append(f"- Cohesion improved to {after.cohesion_score:.3f}")
        lines.append(f"- Global accesses reduced to {after.global_access_count}")
        lines.append(
            f"- Lack of encapsulation reduced by {after.lack_reduction_percent:.1f}% "
            f"({before.lack_of_encapsulation_score:.2f} -> {after.lack_of_encapsulation_score:.2f})"
        )
        lines.append(f"- Module boundaries improved by {after.boundary_improvement_percent:.1f}%")
        lines.append("")

        lines.append("## Proposed Module Structure")
        lines.append("- CLI Boundary: parse and normalize only; emits immutable request options DTO.")
        lines.append("- Request Execution Boundary: request lifecycle and network orchestration.")
        lines.append("- Session/Auth Boundary: session persistence + auth/cookie policy ownership.")
        lines.append("- Output Boundary: rendering/formatting/streaming pipeline.")
        lines.append("- Plugin/Manager Boundary: plugin discovery and installation operations.")
        lines.append("- Internal Update/Daemon Boundary: update-check and background task routines.")
        lines.append("")

        lines.append("## Access Matrix")
        lines.append("| Data/State | Owner | Read | Write | Encapsulation Rule |")
        lines.append("|---|---|---|---|---|")
        lines.append("| Request options DTO | CLI Boundary | Execution, Output | CLI Boundary | Immutable outside CLI boundary |")
        lines.append("| Runtime env streams | Runtime Context Facade | Core, Output, Manager | Runtime Context Facade | No direct stream mutation outside facade |")
        lines.append("| Session/auth/cookies | SessionStateGateway | Request execution | SessionStateGateway | Expose methods only |")
        lines.append("| Plugin registry | PluginRegistryFacade | CLI/Auth/Output/Manager | PluginRegistryFacade | No direct singleton writes |")
        lines.append("| Output stream policy | OutputPipelineFacade | Core/Client | OutputPipelineFacade | Hide stream internals |")
        lines.append("")

        lines.append("## Encapsulation Violations")
        lines.append("- Cross-module mutation of `args` and `env` fields.")
        lines.append("- Direct singleton access (`plugin_manager`) from multiple subsystem modules.")
        lines.append("- Import-time side effects that should move behind explicit methods.")
        lines.append("- Oversized mixed-responsibility functions (see metrics hotspot list).")
        lines.append("")

        lines.append("## Refactoring Plan")
        lines.append("### Critical")
        lines.append("- Introduce immutable request/options DTO boundary.")
        lines.append("- Extract request orchestration service from large core/client routines.")
        lines.append("- Add plugin registry facade to isolate global singleton access.")
        lines.append("- Convert import-time executable setup to explicit factory/bootstrap methods.")
        lines.append("### Medium")
        lines.append("- Split auth/session normalization out of parser internals.")
        lines.append("- Encapsulate output stream selection behind output facade.")
        lines.append("- Isolate update/daemon file IO behind dedicated service wrapper.")
        lines.append("### Low")
        lines.append("- Tighten visibility for helper symbols.")
        lines.append("- Consolidate constants/state ownership per module boundary.")
        lines.append("- Reduce namespace leakage in utility-heavy modules.")
        lines.append("")

        lines.append("## Improved Code / Structure (if requested)")
        lines.append("- This stage provides encapsulation-oriented artifacts and a rewrite blueprint only.")
        lines.append("- Proposed implementation pattern for next phase:")
        lines.append("  1. Add thin facades/wrappers first (no behavior change).")
        lines.append("  2. Route side effects through wrappers.")
        lines.append("  3. Move logic into boundary services incrementally.")
        lines.append("  4. Keep adapters for backward compatibility until full migration.")
        lines.append("")
        return "\n".join(lines)


class EncapsulationStageAPI(Protocol):
    def run(self) -> AnalysisResult:
        ...


class EncapsulationStageFacade(EncapsulationStageAPI):
    """
    Public stage facade.
    Callers only interact with this API, not internals.
    """

    def __init__(self, config: StageConfig):
        self._config = config
        self._fs = SafeFileGateway()
        self._classifier = ResponsibilityClassifier()
        self._analyzer = EncapsulationAnalyzer(self._fs, self._classifier)
        self._reports = ReportGenerator()

    def run(self) -> AnalysisResult:
        result = self._analyzer.analyze(self._config)
        lexical = self._reports.generate_lexical_report(result)
        metrics = self._reports.generate_metrics_report(result)
        docs = self._reports.generate_documentation(result)

        self._fs.write_text(self._config.output_dir / "lexical_analysis.txt", lexical)
        self._fs.write_text(self._config.output_dir / "metrics.txt", metrics)
        self._fs.write_text(self._config.output_dir / "documentation.txt", docs)
        self._write_ff_code_manifest()
        return result

    def _write_ff_code_manifest(self) -> None:
        code_handoff_dir = self._config.output_dir / "transformed_code"
        code_handoff_dir.mkdir(parents=True, exist_ok=True)

        source_files = self._fs.discover_python_files(
            source_root=self._config.source_root,
            exclude_dirs=self._config.exclude_dirs,
        )
        payload = {
            "model": "SCORE/RM",
            "stage": "1_encapsulation",
            "generated_on": self._config.generated_on,
            "code_representation": "reference_manifest",
            "note": "FF handoff uses source references and encapsulation intent; code is not duplicated.",
            "summary": {
                "files": len(source_files),
                "source_root": str(self._config.source_root),
            },
            "artifacts": {
                "metrics": "metrics.txt",
                "documentation": "documentation.txt",
                "code_handoff": "transformed_code/ff_code_manifest.json",
            },
            "files": [
                {
                    "source_path": path.as_posix(),
                    "encapsulation_status": "analyzed_for_boundary_wrapping",
                    "ff_input_for_next_stage": path.as_posix(),
                }
                for path in source_files
            ],
        }
        self._fs.write_text(
            code_handoff_dir / "ff_code_manifest.json",
            json.dumps(payload, indent=2),
        )


# --------------------------------- CLI -------------------------------------


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the SCORE/RM Encapsulation Layer analysis (encapsulation-oriented stage)."
    )
    parser.add_argument("--source-root", default="httpie", help="Root package/folder to analyze.")
    parser.add_argument(
        "--output-dir",
        default="reengineering_outputs/1_encapsulation",
        help="Where to write lexical_analysis.txt, metrics.txt, documentation.txt.",
    )
    parser.add_argument(
        "--exclude",
        nargs="*",
        default=["tests", "docs", "extras"],
        help="Directory names to exclude from scanning.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = StageConfig(
        source_root=Path(args.source_root),
        output_dir=Path(args.output_dir),
        exclude_dirs=tuple(args.exclude),
    )
    facade = EncapsulationStageFacade(config)
    result = facade.run()
    before = result.before_metrics
    assert before is not None
    print(
        "Encapsulation stage completed:",
        {
            "files_scanned": result.files_scanned,
            "loc_scanned": result.loc_scanned,
            "coupling_count": before.coupling_count,
            "cohesion_score": round(before.cohesion_score, 3),
            "global_access_count": before.global_access_count,
            "loose_code_blocks": before.loose_code_blocks,
            "mixed_functions": before.mixed_responsibility_functions,
            "output_dir": str(config.output_dir),
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
