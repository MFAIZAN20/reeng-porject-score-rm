#!/usr/bin/env python3
"""
Causation Layer Stage (SCORE/RM) - Chained from Abstraction

Input artifacts (from previous stage):
  - reengineering_outputs/5_abstraction/abstracted_code/ff_code_manifest.json
  - reengineering_outputs/5_abstraction/metrics.txt
  - reengineering_outputs/5_abstraction/documentation.txt

Output artifacts:
  - reengineering_outputs/6_causation/metrics.txt
  - reengineering_outputs/6_causation/documentation.txt
  - reengineering_outputs/6_causation/diagrams/causal_traceability.mmd
  - reengineering_outputs/6_causation/causal_specs/ff_code_manifest.json
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Dict, List, Set, Tuple


@dataclass(frozen=True)
class StageConfig:
    project_root: Path
    stage5_manifest: Path
    stage5_metrics: Path
    stage5_docs: Path
    output_dir: Path

    @property
    def causal_specs_dir(self) -> Path:
        return self.output_dir / "causal_specs"

    @property
    def diagrams_dir(self) -> Path:
        return self.output_dir / "diagrams"


def resolve_path(path: Path, project_root: Path) -> Path:
    if path.is_absolute():
        return path
    if path.exists():
        return path.resolve()
    return (project_root / path).resolve()


def priority_for_requirement(severity: int) -> str:
    if severity >= 8:
        return "P1"
    if severity >= 5:
        return "P2"
    return "P3"


def shorten_id(text: str) -> str:
    cleaned = "".join(ch for ch in text if ch.isalnum())
    return cleaned.upper()[:10] or "GEN"


def domain_rank_score(units: List[Dict[str, object]]) -> int:
    non_pure = sum(int(u.get("non_pure_functions", 0)) for u in units)
    side_effect = sum(1 for u in units if u.get("abstraction_type") == "SideEffectAdapter")
    stateful = sum(1 for u in units if u.get("abstraction_type") == "StatefulService")
    return non_pure + (2 * side_effect) + stateful


def build_requirement(
    req_id: str,
    domain: str,
    title: str,
    cause: str,
    intent: str,
    specification: str,
    acceptance_criteria: List[str],
    source_units: List[str],
    severity: int,
) -> Dict[str, object]:
    return {
        "id": req_id,
        "domain": domain,
        "title": title,
        "cause": cause,
        "intent": intent,
        "specification": specification,
        "acceptance_criteria": acceptance_criteria,
        "source_units": source_units,
        "priority": priority_for_requirement(severity),
        "severity": severity,
        "ff_input_for_next_stage": req_id,
    }


def build_domain_requirements(domain: str, units: List[Dict[str, object]], req_offset: int) -> List[Dict[str, object]]:
    requirements: List[Dict[str, object]] = []
    unit_names = [str(u["unit_name"]) for u in units]
    unit_names_sorted = sorted(unit_names)
    non_pure_total = sum(int(u.get("non_pure_functions", 0)) for u in units)
    unit_count = len(units)
    stateful_units = [u for u in units if u.get("abstraction_type") == "StatefulService"]
    side_effect_units = [u for u in units if u.get("abstraction_type") == "SideEffectAdapter"]
    hybrid_units = [u for u in units if u.get("abstraction_type") == "HybridService"]

    dep_counts = [len(list(u.get("dependency_modules", []))) for u in units]
    avg_dep = (sum(dep_counts) / len(dep_counts)) if dep_counts else 0.0

    domain_token = shorten_id(domain)

    # R1: Domain boundary contract requirement
    r1 = build_requirement(
        req_id=f"CAUS-{domain_token}-{req_offset:02d}",
        domain=domain,
        title=f"{domain} Boundary Contract",
        cause="Behavioral coupling across domain operations",
        intent="Stabilize unit interactions with explicit interface contracts",
        specification=(
            f"All {domain} units must expose explicit request/response contracts for public operations "
            "and avoid implicit data mutation across unit boundaries."
        ),
        acceptance_criteria=[
            "Every unit lists public operations and their input/output schema.",
            "Cross-unit calls reference contract names rather than internal symbols.",
            "No undocumented mutable data passed across domain unit boundaries.",
        ],
        source_units=unit_names_sorted,
        severity=7 if non_pure_total > 20 else 5,
    )
    requirements.append(r1)

    # R2: Stateful isolation (only when needed)
    if stateful_units or hybrid_units:
        state_units = sorted(str(u["unit_name"]) for u in (stateful_units + hybrid_units))
        r2 = build_requirement(
            req_id=f"CAUS-{domain_token}-{req_offset + 1:02d}",
            domain=domain,
            title=f"{domain} State Isolation",
            cause="State mutation pressure observed in interpreted functions",
            intent="Reduce causal defects from hidden shared state",
            specification=(
                "Stateful behaviors must be isolated behind dedicated services with controlled lifecycle; "
                "state reads/writes should be explicit and testable."
            ),
            acceptance_criteria=[
                "Each stateful unit declares owned state and mutation points.",
                "State mutation paths are covered by deterministic tests.",
                "No state access through global variables without wrappers.",
            ],
            source_units=state_units,
            severity=8 if len(state_units) >= 5 else 6,
        )
        requirements.append(r2)

    # R3: Side-effect containment (only when needed)
    if side_effect_units:
        side_units = sorted(str(u["unit_name"]) for u in side_effect_units)
        r3 = build_requirement(
            req_id=f"CAUS-{domain_token}-{req_offset + 2:02d}",
            domain=domain,
            title=f"{domain} Side-Effect Containment",
            cause="IO and integration effects are entangled with domain logic",
            intent="Separate deterministic logic from external side effects",
            specification=(
                "Side-effect adapters must be isolated from core computation; "
                "domain logic should call adapter interfaces instead of direct IO/network APIs."
            ),
            acceptance_criteria=[
                "Adapter interfaces are defined and documented.",
                "Core logic can execute with mocked adapters.",
                "External calls include error mapping to domain error model.",
            ],
            source_units=side_units,
            severity=9 if len(side_units) >= 3 else 7,
        )
        requirements.append(r3)

    # R4: Dependency rationalization
    if avg_dep >= 8:
        heavy_units = sorted(
            str(u["unit_name"])
            for u in units
            if len(list(u.get("dependency_modules", []))) >= 8
        )
        r4 = build_requirement(
            req_id=f"CAUS-{domain_token}-{req_offset + 3:02d}",
            domain=domain,
            title=f"{domain} Dependency Rationalization",
            cause="High dependency density increases causal fragility",
            intent="Minimize unnecessary coupling and improve replaceability",
            specification=(
                "Reduce direct dependency fan-out by introducing composition boundaries "
                "and shared provider modules where appropriate."
            ),
            acceptance_criteria=[
                "Dependency inventory exists for each heavy unit.",
                "At least one intermediate composition boundary is introduced per heavy unit.",
                "Removed dependencies are documented with replacement path.",
            ],
            source_units=heavy_units or unit_names_sorted,
            severity=6,
        )
        requirements.append(r4)

    # R5: Verification readiness
    req_tail = req_offset + 4
    r5 = build_requirement(
        req_id=f"CAUS-{domain_token}-{req_tail:02d}",
        domain=domain,
        title=f"{domain} Verification Readiness",
        cause="Need forward traceability to regeneration/certification",
        intent="Ensure each domain can be regenerated and certified deterministically",
        specification=(
            "Each domain unit shall provide requirement-to-operation trace links and objective test criteria "
            "to support regeneration outputs and certification evidence."
        ),
        acceptance_criteria=[
            "Every unit has mapped requirements and measurable assertions.",
            "Trace links from requirement IDs to operations are complete.",
            "Certification evidence bundle format is defined per domain.",
        ],
        source_units=unit_names_sorted,
        severity=7 if unit_count >= 8 else 5,
    )
    requirements.append(r5)

    return requirements


def write_traceability_diagram(path: Path, domain_requirements: Dict[str, List[Dict[str, object]]]) -> None:
    lines: List[str] = []
    lines.append("flowchart LR")
    lines.append("  ROOT[SCORE/RM Causation Requirements]")
    for domain in sorted(domain_requirements.keys()):
        dom_id = f"D_{shorten_id(domain)}"
        lines.append(f"  ROOT --> {dom_id}[{domain}]")
        for req in domain_requirements[domain][:6]:
            req_id = str(req["id"]).replace("-", "_")
            lines.append(f"  {dom_id} --> {req_id}[{req['id']}\\n{req['priority']}]")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_causation(config: StageConfig) -> None:
    if not config.stage5_manifest.exists():
        raise FileNotFoundError(
            f"Abstraction manifest not found: {config.stage5_manifest}\n"
            "Run stage 5 first."
        )

    payload = json.loads(config.stage5_manifest.read_text(encoding="utf-8", errors="ignore"))
    units = payload.get("units", [])
    if not isinstance(units, list):
        units = []

    config.output_dir.mkdir(parents=True, exist_ok=True)
    config.causal_specs_dir.mkdir(parents=True, exist_ok=True)
    config.diagrams_dir.mkdir(parents=True, exist_ok=True)

    by_domain: Dict[str, List[Dict[str, object]]] = {}
    for unit in units:
        if not isinstance(unit, dict):
            continue
        domain = str(unit.get("domain", "UNCLASSIFIED"))
        by_domain.setdefault(domain, []).append(unit)

    domain_requirements: Dict[str, List[Dict[str, object]]] = {}
    all_requirements: List[Dict[str, object]] = []

    req_cursor = 1
    for domain, domain_units in sorted(by_domain.items(), key=lambda kv: domain_rank_score(kv[1]), reverse=True):
        reqs = build_domain_requirements(domain, domain_units, req_cursor)
        domain_requirements[domain] = reqs
        all_requirements.extend(reqs)
        req_cursor += 10

    covered_units: Set[str] = set()
    links_total = 0
    for req in all_requirements:
        src_units = req.get("source_units", [])
        if isinstance(src_units, list):
            links_total += len(src_units)
            covered_units.update(str(u) for u in src_units)

    total_units = len(units)
    coverage_percent = (len(covered_units) / total_units * 100.0) if total_units else 0.0
    p1_count = sum(1 for req in all_requirements if req.get("priority") == "P1")
    p2_count = sum(1 for req in all_requirements if req.get("priority") == "P2")
    p3_count = sum(1 for req in all_requirements if req.get("priority") == "P3")

    summary = {
        "domains": len(by_domain),
        "units": total_units,
        "requirements": len(all_requirements),
        "trace_links": links_total,
        "unit_coverage_percent": round(coverage_percent, 2),
        "priority_counts": {"P1": p1_count, "P2": p2_count, "P3": p3_count},
    }

    causal_manifest = {
        "model": "SCORE/RM",
        "stage": "6_causation",
        "generated_on": date.today().isoformat(),
        "code_representation": "causal_requirements_manifest",
        "note": (
            "FF handoff is represented as requirement/spec causation units with traceability "
            "to abstraction units; this is the regeneration-ready input."
        ),
        "input_artifacts": {
            "code": str(config.stage5_manifest),
            "metrics": str(config.stage5_metrics),
            "documentation": str(config.stage5_docs),
        },
        "summary": summary,
        "domain_order_by_risk": [
            domain
            for domain, _ in sorted(by_domain.items(), key=lambda kv: domain_rank_score(kv[1]), reverse=True)
        ],
        "requirements": all_requirements,
    }

    manifest_path = config.causal_specs_dir / "ff_code_manifest.json"
    manifest_path.write_text(json.dumps(causal_manifest, indent=2) + "\n", encoding="utf-8")

    diagram_path = config.diagrams_dir / "causal_traceability.mmd"
    write_traceability_diagram(diagram_path, domain_requirements)

    metrics_lines: List[str] = []
    metrics_lines.append("========== CAUSATION METRICATION OUTPUT (SCORE/RM) ==========")
    metrics_lines.append(f"Generated: {date.today().isoformat()}")
    metrics_lines.append("")
    metrics_lines.append("Stage Chaining:")
    metrics_lines.append(f"- Input FF/code artifact: {config.stage5_manifest}")
    metrics_lines.append(f"- Input MF/metrics artifact: {config.stage5_metrics}")
    metrics_lines.append(f"- Input DF/docs artifact: {config.stage5_docs}")
    metrics_lines.append(f"- Output FF/code artifact: {manifest_path}")
    metrics_lines.append("")
    metrics_lines.append("Causation Summary:")
    metrics_lines.append(f"- Domains analyzed: {summary['domains']}")
    metrics_lines.append(f"- Units analyzed: {summary['units']}")
    metrics_lines.append(f"- Requirements generated: {summary['requirements']}")
    metrics_lines.append(f"- Trace links: {summary['trace_links']}")
    metrics_lines.append(f"- Unit coverage: {summary['unit_coverage_percent']}%")
    metrics_lines.append(f"- Priority counts: P1={p1_count}, P2={p2_count}, P3={p3_count}")
    metrics_lines.append("")
    metrics_lines.append("Domain Risk Ranking (high -> low):")
    for domain in causal_manifest["domain_order_by_risk"]:
        d_units = by_domain.get(domain, [])
        metrics_lines.append(
            f"- {domain}: score={domain_rank_score(d_units)}, units={len(d_units)}"
        )
    (config.output_dir / "metrics.txt").write_text("\n".join(metrics_lines) + "\n", encoding="utf-8")

    docs_lines: List[str] = []
    docs_lines.append("Causation Stage Documentation (SCORE/RM)")
    docs_lines.append("")
    docs_lines.append("Layer chaining:")
    docs_lines.append("- This stage consumes abstraction artifacts from (N-1).")
    docs_lines.append(f"- (N-1)-FF input: {config.stage5_manifest}")
    docs_lines.append(f"- (N-1)-MF input: {config.stage5_metrics}")
    docs_lines.append(f"- (N-1)-DF input: {config.stage5_docs}")
    docs_lines.append(f"- (N)-FF output: {manifest_path}")
    docs_lines.append("")
    docs_lines.append("Causation objective:")
    docs_lines.append("- Convert abstraction units into requirement/spec causality.")
    docs_lines.append("- Explain why domain constraints are needed (state, side effects, dependency density).")
    docs_lines.append("- Produce regeneration-ready requirement IDs and acceptance criteria.")
    docs_lines.append("")
    docs_lines.append("Generated requirement themes:")
    docs_lines.append("- Boundary contracts")
    docs_lines.append("- State isolation")
    docs_lines.append("- Side-effect containment")
    docs_lines.append("- Dependency rationalization")
    docs_lines.append("- Verification readiness")
    docs_lines.append("")
    docs_lines.append("Domain requirement counts:")
    for domain in causal_manifest["domain_order_by_risk"]:
        docs_lines.append(f"- {domain}: {len(domain_requirements.get(domain, []))} requirements")
        for req in domain_requirements.get(domain, [])[:5]:
            docs_lines.append(
                f"  - {req['id']} [{req['priority']}] {req['title']} "
                f"(units={len(req['source_units'])})"
            )
    docs_lines.append("")
    docs_lines.append("Diagram artifact:")
    docs_lines.append(f"- {diagram_path}")
    (config.output_dir / "documentation.txt").write_text("\n".join(docs_lines) + "\n", encoding="utf-8")

    print("Causation stage complete.")
    print(f"- Requirements generated: {summary['requirements']}")
    print(f"- Unit traceability coverage: {summary['unit_coverage_percent']}%")
    print(f"- Output manifest: {manifest_path}")


def parse_args() -> argparse.Namespace:
    default_project_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(
        description="Run SCORE/RM Causation stage from Abstraction artifacts."
    )
    parser.add_argument(
        "--project-root",
        default=str(default_project_root),
        help="Project root for resolving relative paths.",
    )
    parser.add_argument(
        "--stage5-manifest",
        default="reengineering_outputs/5_abstraction/abstracted_code/ff_code_manifest.json",
        help="Input FF/code manifest from stage 5.",
    )
    parser.add_argument(
        "--stage5-metrics",
        default="reengineering_outputs/5_abstraction/metrics.txt",
        help="Input metrics artifact from stage 5.",
    )
    parser.add_argument(
        "--stage5-docs",
        default="reengineering_outputs/5_abstraction/documentation.txt",
        help="Input docs artifact from stage 5.",
    )
    parser.add_argument(
        "--output-dir",
        default="reengineering_outputs/6_causation",
        help="Output directory for stage 6 artifacts.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    project_root = Path(args.project_root).resolve()
    config = StageConfig(
        project_root=project_root,
        stage5_manifest=resolve_path(Path(args.stage5_manifest), project_root),
        stage5_metrics=resolve_path(Path(args.stage5_metrics), project_root),
        stage5_docs=resolve_path(Path(args.stage5_docs), project_root),
        output_dir=resolve_path(Path(args.output_dir), project_root),
    )
    run_causation(config)


if __name__ == "__main__":
    main()
