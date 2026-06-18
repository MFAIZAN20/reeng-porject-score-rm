#!/usr/bin/env python3
"""
Abstraction Layer Stage (SCORE/RM) - Chained from Interpretation

Input artifacts (from previous stage):
  - reengineering_outputs/4_interpretation/interpreted_code/ff_code_manifest.json
  - reengineering_outputs/4_interpretation/metrics.txt
  - reengineering_outputs/4_interpretation/documentation.txt

Output artifacts:
  - reengineering_outputs/5_abstraction/metrics.txt
  - reengineering_outputs/5_abstraction/documentation.txt
  - reengineering_outputs/5_abstraction/diagrams/domain_abstraction.mmd
  - reengineering_outputs/5_abstraction/abstracted_code/ff_code_manifest.json
"""

from __future__ import annotations

import argparse
import ast
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Dict, List, Set, Tuple


CLASSIFICATION_KEYS = {
    "pure_candidate",
    "global_state_dependent",
    "object_state_mutating",
    "io_or_side_effecting",
}


@dataclass(frozen=True)
class StageConfig:
    project_root: Path
    stage4_manifest: Path
    stage4_metrics: Path
    stage4_docs: Path
    output_dir: Path

    @property
    def abstracted_code_dir(self) -> Path:
        return self.output_dir / "abstracted_code"

    @property
    def diagrams_dir(self) -> Path:
        return self.output_dir / "diagrams"


def resolve_path(path: Path, project_root: Path) -> Path:
    if path.is_absolute():
        return path
    if path.exists():
        return path.resolve()
    return (project_root / path).resolve()


def domain_from_path(relative_path: str) -> str:
    p = relative_path.lower()
    if "/cli/" in p:
        return "CLI"
    if "/output/" in p:
        return "OUTPUT"
    if "/manager/" in p or "/plugins/" in p:
        return "PLUGIN_MGMT"
    if any(tag in p for tag in ("/sessions.py", "/cookies.py", "/ssl_", "/legacy/")):
        return "SESSION_AUTH"
    if "/internal/" in p:
        return "INTERNAL"
    return "CORE_RUNTIME"


def to_pascal(name: str) -> str:
    parts: List[str] = []
    current = ""
    for ch in name:
        if ch.isalnum():
            current += ch
        else:
            if current:
                parts.append(current)
                current = ""
    if current:
        parts.append(current)
    return "".join(part.capitalize() for part in parts if part)


def abstraction_type(classification_counts: Dict[str, int]) -> str:
    pure = classification_counts.get("pure_candidate", 0)
    global_dep = classification_counts.get("global_state_dependent", 0)
    obj_mut = classification_counts.get("object_state_mutating", 0)
    side_fx = classification_counts.get("io_or_side_effecting", 0)
    total = pure + global_dep + obj_mut + side_fx
    if total == 0:
        return "EmptyUnit"
    if global_dep + obj_mut + side_fx == 0:
        return "StatelessUtility"
    if obj_mut >= max(global_dep, side_fx):
        return "StatefulService"
    if side_fx >= max(global_dep, obj_mut):
        return "SideEffectAdapter"
    return "HybridService"


def parse_imports(source_path: Path) -> List[str]:
    if not source_path.exists():
        return []
    try:
        tree = ast.parse(source_path.read_text(encoding="utf-8", errors="ignore"))
    except SyntaxError:
        return []

    imports: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module.split(".")[0])
    return sorted(imports)


def write_mermaid_diagram(
    output_path: Path,
    domain_units: Dict[str, List[Dict[str, object]]],
) -> None:
    lines: List[str] = []
    lines.append("flowchart LR")
    lines.append("  ROOT[SCORE/RM Abstraction Layer]")

    for domain in sorted(domain_units.keys()):
        dom_id = f"DOM_{domain}"
        lines.append(f"  ROOT --> {dom_id}[{domain}]")
        for idx, unit in enumerate(domain_units[domain][:8], start=1):
            unit_id = f"{dom_id}_{idx}"
            unit_name = str(unit["unit_name"]).replace('"', "")
            unit_type = str(unit["abstraction_type"])
            lines.append(f"  {dom_id} --> {unit_id}[{unit_name}\\n{unit_type}]")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_abstraction(config: StageConfig) -> None:
    if not config.stage4_manifest.exists():
        raise FileNotFoundError(
            f"Interpretation manifest not found: {config.stage4_manifest}\n"
            "Run stage 4 first."
        )

    payload = json.loads(config.stage4_manifest.read_text(encoding="utf-8", errors="ignore"))
    files = payload.get("files", [])

    config.output_dir.mkdir(parents=True, exist_ok=True)
    config.abstracted_code_dir.mkdir(parents=True, exist_ok=True)
    config.diagrams_dir.mkdir(parents=True, exist_ok=True)

    abstraction_units: List[Dict[str, object]] = []
    domain_units: Dict[str, List[Dict[str, object]]] = {}
    domain_function_totals: Dict[str, int] = {}
    domain_non_pure_totals: Dict[str, int] = {}

    for entry in files:
        rel_path = entry.get("relative_path")
        if not rel_path:
            continue
        functions = entry.get("functions", [])
        if not isinstance(functions, list):
            functions = []

        counts = {k: 0 for k in CLASSIFICATION_KEYS}
        operations: List[str] = []
        for fn in functions:
            if not isinstance(fn, dict):
                continue
            cls = fn.get("classification")
            if cls in counts:
                counts[cls] += 1
            name = fn.get("name")
            if isinstance(name, str):
                operations.append(name)

        stem = Path(rel_path).stem
        parent = Path(rel_path).parent.name
        domain = domain_from_path(rel_path)
        unit_name = f"{to_pascal(parent)}{to_pascal(stem)}"
        unit_kind = abstraction_type(counts)

        normalized_input_path = entry.get("normalized_input_path", "")
        source_path = Path(normalized_input_path) if normalized_input_path else Path()
        imports = parse_imports(source_path) if source_path else []

        unique_ops = sorted(set(operations))
        exposed_ops = unique_ops[:20]
        non_pure = counts["global_state_dependent"] + counts["object_state_mutating"] + counts["io_or_side_effecting"]

        unit = {
            "unit_name": unit_name,
            "source_file": rel_path,
            "domain": domain,
            "abstraction_type": unit_kind,
            "classification_counts": counts,
            "non_pure_functions": non_pure,
            "public_operations": exposed_ops,
            "dependency_modules": imports,
            "ff_input_for_next_stage": unit_name,
        }
        abstraction_units.append(unit)
        domain_units.setdefault(domain, []).append(unit)
        domain_function_totals[domain] = domain_function_totals.get(domain, 0) + len(functions)
        domain_non_pure_totals[domain] = domain_non_pure_totals.get(domain, 0) + non_pure

    for domain in domain_units:
        domain_units[domain].sort(key=lambda x: (int(x["non_pure_functions"]), len(x["public_operations"])), reverse=True)

    summary = {
        "files": len(files),
        "abstraction_units": len(abstraction_units),
        "domains": len(domain_units),
        "stateless_utilities": sum(1 for u in abstraction_units if u["abstraction_type"] == "StatelessUtility"),
        "stateful_services": sum(1 for u in abstraction_units if u["abstraction_type"] == "StatefulService"),
        "side_effect_adapters": sum(1 for u in abstraction_units if u["abstraction_type"] == "SideEffectAdapter"),
        "hybrid_services": sum(1 for u in abstraction_units if u["abstraction_type"] == "HybridService"),
    }

    manifest = {
        "model": "SCORE/RM",
        "stage": "5_abstraction",
        "generated_on": date.today().isoformat(),
        "code_representation": "abstraction_model_manifest",
        "note": "FF handoff is represented as domain abstraction units and operations; source code is referenced, not duplicated.",
        "input_artifacts": {
            "code": str(config.stage4_manifest),
            "metrics": str(config.stage4_metrics),
            "documentation": str(config.stage4_docs),
        },
        "summary": summary,
        "domains": [
            {
                "name": domain,
                "unit_count": len(units),
                "function_count": domain_function_totals.get(domain, 0),
                "non_pure_function_count": domain_non_pure_totals.get(domain, 0),
                "top_units": [u["unit_name"] for u in units[:8]],
            }
            for domain, units in sorted(domain_units.items())
        ],
        "units": abstraction_units,
    }

    manifest_path = config.abstracted_code_dir / "ff_code_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    diagram_path = config.diagrams_dir / "domain_abstraction.mmd"
    write_mermaid_diagram(diagram_path, domain_units)

    metrics_lines: List[str] = []
    metrics_lines.append("========== ABSTRACTION METRICATION OUTPUT (SCORE/RM) ==========")
    metrics_lines.append(f"Generated: {date.today().isoformat()}")
    metrics_lines.append("")
    metrics_lines.append("Stage Chaining:")
    metrics_lines.append(f"- Input FF/code artifact: {config.stage4_manifest}")
    metrics_lines.append(f"- Input MF/metrics artifact: {config.stage4_metrics}")
    metrics_lines.append(f"- Input DF/docs artifact: {config.stage4_docs}")
    metrics_lines.append(f"- Output FF/code artifact: {manifest_path}")
    metrics_lines.append("")
    metrics_lines.append("Abstraction Summary:")
    metrics_lines.append(f"- Files interpreted: {summary['files']}")
    metrics_lines.append(f"- Abstraction units: {summary['abstraction_units']}")
    metrics_lines.append(f"- Domains: {summary['domains']}")
    metrics_lines.append(f"- Stateless utilities: {summary['stateless_utilities']}")
    metrics_lines.append(f"- Stateful services: {summary['stateful_services']}")
    metrics_lines.append(f"- Side-effect adapters: {summary['side_effect_adapters']}")
    metrics_lines.append(f"- Hybrid services: {summary['hybrid_services']}")
    metrics_lines.append("")
    metrics_lines.append("Domain Breakdown:")
    metrics_lines.append("domain | units | functions | non_pure_functions")
    for domain in sorted(domain_units.keys()):
        metrics_lines.append(
            f"{domain} | {len(domain_units[domain])} | "
            f"{domain_function_totals.get(domain, 0)} | {domain_non_pure_totals.get(domain, 0)}"
        )
    (config.output_dir / "metrics.txt").write_text("\n".join(metrics_lines) + "\n", encoding="utf-8")

    docs_lines: List[str] = []
    docs_lines.append("Abstraction Stage Documentation (SCORE/RM)")
    docs_lines.append("")
    docs_lines.append("Layer chaining:")
    docs_lines.append("- This stage consumes interpretation code/metrics/docs artifacts from (N-1).")
    docs_lines.append(f"- (N-1)-FF input: {config.stage4_manifest}")
    docs_lines.append(f"- (N-1)-MF input: {config.stage4_metrics}")
    docs_lines.append(f"- (N-1)-DF input: {config.stage4_docs}")
    docs_lines.append(f"- (N)-FF output: {manifest_path}")
    docs_lines.append("")
    docs_lines.append("Abstraction strategy:")
    docs_lines.append("- Group file-level interpreted functions into domain units.")
    docs_lines.append("- Promote mostly pure modules to `StatelessUtility`.")
    docs_lines.append("- Promote state-heavy modules to `StatefulService`.")
    docs_lines.append("- Promote IO-heavy modules to `SideEffectAdapter`.")
    docs_lines.append("- Keep mixed behavior as `HybridService` for later causation modeling.")
    docs_lines.append("")
    docs_lines.append("Domain highlights:")
    for domain in sorted(domain_units.keys()):
        docs_lines.append(
            f"- {domain}: {len(domain_units[domain])} units, "
            f"{domain_function_totals.get(domain, 0)} functions, "
            f"{domain_non_pure_totals.get(domain, 0)} non-pure"
        )
        for unit in domain_units[domain][:6]:
            docs_lines.append(
                f"  - {unit['unit_name']} ({unit['abstraction_type']}), "
                f"ops={len(unit['public_operations'])}, non_pure={unit['non_pure_functions']}"
            )
    docs_lines.append("")
    docs_lines.append("Diagram artifact:")
    docs_lines.append(f"- {diagram_path}")
    (config.output_dir / "documentation.txt").write_text("\n".join(docs_lines) + "\n", encoding="utf-8")

    print("Abstraction stage complete.")
    print(f"- Abstraction units: {summary['abstraction_units']}")
    print(f"- Domains: {summary['domains']}")
    print(f"- Manifest: {manifest_path}")


def parse_args() -> argparse.Namespace:
    default_project_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(
        description="Run SCORE/RM Abstraction stage from Interpretation artifacts."
    )
    parser.add_argument(
        "--project-root",
        default=str(default_project_root),
        help="Project root for resolving relative paths.",
    )
    parser.add_argument(
        "--stage4-manifest",
        default="reengineering_outputs/4_interpretation/interpreted_code/ff_code_manifest.json",
        help="Input FF/code manifest from stage 4.",
    )
    parser.add_argument(
        "--stage4-metrics",
        default="reengineering_outputs/4_interpretation/metrics.txt",
        help="Input metrics artifact from stage 4.",
    )
    parser.add_argument(
        "--stage4-docs",
        default="reengineering_outputs/4_interpretation/documentation.txt",
        help="Input docs artifact from stage 4.",
    )
    parser.add_argument(
        "--output-dir",
        default="reengineering_outputs/5_abstraction",
        help="Output directory for stage 5 artifacts.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    project_root = Path(args.project_root).resolve()
    config = StageConfig(
        project_root=project_root,
        stage4_manifest=resolve_path(Path(args.stage4_manifest), project_root),
        stage4_metrics=resolve_path(Path(args.stage4_metrics), project_root),
        stage4_docs=resolve_path(Path(args.stage4_docs), project_root),
        output_dir=resolve_path(Path(args.output_dir), project_root),
    )
    run_abstraction(config)


if __name__ == "__main__":
    main()
