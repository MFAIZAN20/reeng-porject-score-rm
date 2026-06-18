#!/usr/bin/env python3
"""
Normalization Layer Stage (SCORE/RM) - Chained from Transformation

This stage MUST start from the previous layer outputs, not from scratch.
Input artifact:
  - reengineering_outputs/2_transformation/transformation_report.txt

Output artifacts:
  - reengineering_outputs/3_normalization/normalized_code/**.py
  - reengineering_outputs/3_normalization/metrics.txt
  - reengineering_outputs/3_normalization/documentation.txt
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from datetime import date
from itertools import zip_longest
from pathlib import Path
from typing import Dict, List, Set


REPORT_LINE_PATTERN = re.compile(r"^(.+?\.py):(\d+):")


@dataclass(frozen=True)
class StageConfig:
    stage2_code_manifest: Path
    stage2_report: Path
    project_root: Path
    output_dir: Path

    @property
    def normalized_code_dir(self) -> Path:
        return self.output_dir / "normalized_code"


@dataclass(frozen=True)
class FileMetric:
    file_path: str
    hotspot_count: int
    loc_before: int
    loc_after: int
    leading_tab_lines_before: int
    leading_tab_lines_after: int
    trailing_ws_lines_before: int
    trailing_ws_lines_after: int
    extra_blank_lines_before: int
    extra_blank_lines_after: int
    changed_line_count: int
    was_changed: bool


@dataclass(frozen=True)
class StageResult:
    metrics: List[FileMetric]
    missing_files: List[str]
    total_hotspots: int
    source_artifact: Path


def parse_transformation_report(report_path: Path) -> Dict[str, Set[int]]:
    """Extract file->hotspot line mapping from stage-2 report."""
    if not report_path.exists():
        raise FileNotFoundError(
            f"Stage-2 report not found: {report_path}\n"
            "Run transformation stage first and generate transformation_report.txt."
        )

    file_hotspots: Dict[str, Set[int]] = {}
    for raw_line in report_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        match = REPORT_LINE_PATTERN.match(raw_line.strip())
        if not match:
            continue
        raw_path, line_str = match.groups()
        line_no = int(line_str)
        file_hotspots.setdefault(raw_path, set()).add(line_no)
    return file_hotspots


def parse_code_manifest(manifest_path: Path) -> Dict[str, Set[int]]:
    """Extract file->hotspot mapping from stage-2 FF code manifest."""
    if not manifest_path.exists():
        raise FileNotFoundError(f"Stage-2 FF code manifest not found: {manifest_path}")

    payload = json.loads(manifest_path.read_text(encoding="utf-8", errors="ignore"))
    entries = payload.get("files", [])

    file_hotspots: Dict[str, Set[int]] = {}
    for entry in entries:
        source_path = entry.get("source_path")
        if not source_path:
            continue
        hotspot_lines = entry.get("hotspot_lines", [])
        line_set = {int(v) for v in hotspot_lines if isinstance(v, (int, str))}
        file_hotspots[source_path] = line_set
    return file_hotspots


def resolve_source_path(raw_path: str, project_root: Path, report_dir: Path) -> Path | None:
    candidates: List[Path] = []
    p = Path(raw_path)

    if p.is_absolute():
        candidates.append(p)
    else:
        stripped = raw_path.lstrip("./")
        candidates.append(report_dir / raw_path)
        candidates.append(report_dir / stripped)
        candidates.append(project_root / raw_path)
        candidates.append(project_root / stripped)

    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate.resolve()
    return None


def count_extra_blank_lines(lines: List[str]) -> int:
    extra = 0
    run = 0
    for line in lines:
        if line.strip() == "":
            run += 1
            if run > 2:
                extra += 1
        else:
            run = 0
    return extra


def normalize_source(text: str) -> str:
    normalized_lines: List[str] = []

    for line in text.splitlines():
        stripped = line.lstrip(" \t")
        indent = line[: len(line) - len(stripped)]
        expanded_indent = indent.expandtabs(4)
        normalized_lines.append((expanded_indent + stripped).rstrip())

    compacted_lines: List[str] = []
    blank_run = 0
    for line in normalized_lines:
        if line == "":
            blank_run += 1
            if blank_run <= 2:
                compacted_lines.append(line)
        else:
            blank_run = 0
            compacted_lines.append(line)

    return "\n".join(compacted_lines).rstrip() + "\n"


def leading_tab_lines(lines: List[str]) -> int:
    count = 0
    for line in lines:
        prefix = line[: len(line) - len(line.lstrip(" \t"))]
        if "\t" in prefix:
            count += 1
    return count


def trailing_ws_lines(lines: List[str]) -> int:
    return sum(1 for line in lines if line.rstrip() != line)


def changed_line_count(before: List[str], after: List[str]) -> int:
    count = 0
    for old_line, new_line in zip_longest(before, after, fillvalue=""):
        if old_line != new_line:
            count += 1
    return count


def relative_or_name(path: Path, project_root: Path) -> str:
    try:
        return str(path.relative_to(project_root))
    except ValueError:
        return path.name


def write_metrics(config: StageConfig, result: StageResult) -> None:
    metrics_path = config.output_dir / "metrics.txt"
    metrics_path.parent.mkdir(parents=True, exist_ok=True)

    total_files = len(result.metrics)
    changed_files = sum(1 for m in result.metrics if m.was_changed)

    total_before_loc = sum(m.loc_before for m in result.metrics)
    total_after_loc = sum(m.loc_after for m in result.metrics)

    tabs_before = sum(m.leading_tab_lines_before for m in result.metrics)
    tabs_after = sum(m.leading_tab_lines_after for m in result.metrics)
    trailing_before = sum(m.trailing_ws_lines_before for m in result.metrics)
    trailing_after = sum(m.trailing_ws_lines_after for m in result.metrics)
    blank_before = sum(m.extra_blank_lines_before for m in result.metrics)
    blank_after = sum(m.extra_blank_lines_after for m in result.metrics)
    changed_lines = sum(m.changed_line_count for m in result.metrics)

    lines: List[str] = []
    lines.append("========== NORMALIZATION METRICATION OUTPUT (SCORE/RM) ==========")
    lines.append(f"Generated: {date.today().isoformat()}")
    lines.append("")
    lines.append("Stage Chaining:")
    lines.append(f"- Input stage artifact: {result.source_artifact}")
    lines.append(f"- Output stage directory: {config.output_dir}")
    lines.append("")
    lines.append("Scope:")
    lines.append(f"- Files selected from transformation hotspots: {total_files}")
    lines.append(f"- Total hotspot references carried into normalization: {result.total_hotspots}")
    lines.append(f"- Files changed by normalization: {changed_files}")
    lines.append(f"- Missing files referenced by stage-2 report: {len(result.missing_files)}")
    lines.append("")
    lines.append("Before/After:")
    lines.append(f"- LOC: {total_before_loc} -> {total_after_loc}")
    lines.append(f"- Leading-tab lines: {tabs_before} -> {tabs_after}")
    lines.append(f"- Trailing-whitespace lines: {trailing_before} -> {trailing_after}")
    lines.append(f"- Extra blank lines (>2-run): {blank_before} -> {blank_after}")
    lines.append(f"- Total changed lines in normalized copies: {changed_lines}")
    lines.append("")
    lines.append("Per-file snapshot:")
    lines.append(
        "file | hotspots | loc_before | loc_after | tabs_before | tabs_after | "
        "trail_before | trail_after | blank_before | blank_after | changed_lines"
    )
    for item in sorted(result.metrics, key=lambda m: m.hotspot_count, reverse=True):
        lines.append(
            f"{item.file_path} | {item.hotspot_count} | {item.loc_before} | {item.loc_after} | "
            f"{item.leading_tab_lines_before} | {item.leading_tab_lines_after} | "
            f"{item.trailing_ws_lines_before} | {item.trailing_ws_lines_after} | "
            f"{item.extra_blank_lines_before} | {item.extra_blank_lines_after} | {item.changed_line_count}"
        )

    metrics_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_documentation(
    config: StageConfig,
    result: StageResult,
    file_hotspots: Dict[str, Set[int]],
) -> None:
    doc_path = config.output_dir / "documentation.txt"
    doc_path.parent.mkdir(parents=True, exist_ok=True)

    lines: List[str] = []
    lines.append("Normalization Stage Documentation (SCORE/RM)")
    lines.append("")
    lines.append("Layer chaining (fixed):")
    lines.append("- This stage starts from Transformation output, not from a fresh scan.")
    lines.append(f"- Consumed artifact: {result.source_artifact}")
    lines.append("- Carried interface values:")
    lines.append("  - (N-1)-FF: file-level transformation findings")
    lines.append("  - (N-1)-MF: hotspot counts from previous stage")
    lines.append("  - (N-1)-DF: refactoring-plan context for each file")
    lines.append("")
    lines.append("Normalization rules applied:")
    lines.append("- Expand leading tabs to 4 spaces.")
    lines.append("- Remove trailing whitespace.")
    lines.append("- Limit consecutive blank lines to 2.")
    lines.append("- Keep semantics intact; output written as normalized copies.")
    lines.append("")
    lines.append("Files processed:")

    metric_index = {m.file_path: m for m in result.metrics}
    for raw_path in sorted(file_hotspots.keys()):
        metric = metric_index.get(raw_path)
        if metric is None:
            continue
        hotspots = sorted(file_hotspots[raw_path])
        preview = ", ".join(str(x) for x in hotspots[:12])
        if len(hotspots) > 12:
            preview += ", ..."

        lines.append(f"- {raw_path}")
        lines.append(f"  - hotspot lines from transformation: {preview}")
        lines.append(
            f"  - before: tabs={metric.leading_tab_lines_before}, trailing_ws={metric.trailing_ws_lines_before}, "
            f"extra_blank={metric.extra_blank_lines_before}"
        )
        lines.append(
            f"  - after:  tabs={metric.leading_tab_lines_after}, trailing_ws={metric.trailing_ws_lines_after}, "
            f"extra_blank={metric.extra_blank_lines_after}"
        )
        lines.append(f"  - changed lines in normalized copy: {metric.changed_line_count}")

    if result.missing_files:
        lines.append("")
        lines.append("Missing files referenced by transformation report:")
        for missing in sorted(result.missing_files):
            lines.append(f"- {missing}")

    doc_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_normalization(config: StageConfig) -> StageResult:
    config.output_dir.mkdir(parents=True, exist_ok=True)
    config.normalized_code_dir.mkdir(parents=True, exist_ok=True)

    if config.stage2_code_manifest.exists():
        file_hotspots = parse_code_manifest(config.stage2_code_manifest)
        source_artifact = config.stage2_code_manifest
    else:
        file_hotspots = parse_transformation_report(config.stage2_report)
        source_artifact = config.stage2_report

    report_dir = config.stage2_report.parent

    metrics: List[FileMetric] = []
    missing_files: List[str] = []
    total_hotspots = sum(len(lines) for lines in file_hotspots.values())

    for raw_path, hotspots in sorted(file_hotspots.items()):
        source_path = resolve_source_path(raw_path, config.project_root, report_dir)
        if source_path is None:
            missing_files.append(raw_path)
            continue

        source_text = source_path.read_text(encoding="utf-8", errors="ignore")
        normalized_text = normalize_source(source_text)

        before_lines = source_text.splitlines()
        after_lines = normalized_text.rstrip("\n").split("\n") if normalized_text else []

        loc_before = sum(1 for line in before_lines if line.strip())
        loc_after = sum(1 for line in after_lines if line.strip())

        tabs_before = leading_tab_lines(before_lines)
        tabs_after = leading_tab_lines(after_lines)

        trailing_before = trailing_ws_lines(before_lines)
        trailing_after = trailing_ws_lines(after_lines)

        blank_before = count_extra_blank_lines(before_lines)
        blank_after = count_extra_blank_lines(after_lines)

        delta_lines = changed_line_count(before_lines, after_lines)
        changed = source_text != normalized_text

        output_rel = relative_or_name(source_path, config.project_root)
        output_path = config.normalized_code_dir / output_rel
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(normalized_text, encoding="utf-8")

        metrics.append(
            FileMetric(
                file_path=raw_path,
                hotspot_count=len(hotspots),
                loc_before=loc_before,
                loc_after=loc_after,
                leading_tab_lines_before=tabs_before,
                leading_tab_lines_after=tabs_after,
                trailing_ws_lines_before=trailing_before,
                trailing_ws_lines_after=trailing_after,
                extra_blank_lines_before=blank_before,
                extra_blank_lines_after=blank_after,
                changed_line_count=delta_lines,
                was_changed=changed,
            )
        )

    result = StageResult(
        metrics=metrics,
        missing_files=missing_files,
        total_hotspots=total_hotspots,
        source_artifact=source_artifact,
    )
    write_metrics(config, result)
    write_documentation(config, result, file_hotspots)
    return result


def parse_args() -> argparse.Namespace:
    default_project_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(
        description=(
            "Run SCORE/RM Normalization stage from transformation outputs "
            "(fixed chaining: stage-3 starts from stage-2 artifacts)."
        )
    )
    parser.add_argument(
        "--stage2-code-manifest",
        default="reengineering_outputs/2_transformation/transformed_code/ff_code_manifest.json",
        help="Path to stage-2 FF code manifest (preferred).",
    )
    parser.add_argument(
        "--stage2-report",
        default="reengineering_outputs/2_transformation/transformation_report.txt",
        help="Fallback path to stage-2 transformation report.",
    )
    parser.add_argument(
        "--project-root",
        default=str(default_project_root),
        help="Project root used to resolve source paths from the report.",
    )
    parser.add_argument(
        "--output-dir",
        default="reengineering_outputs/3_normalization",
        help="Destination directory for normalization outputs.",
    )
    return parser.parse_args()


def resolve_against_project_root(path: Path, project_root: Path) -> Path:
    if path.is_absolute():
        return path
    if path.exists():
        return path.resolve()
    return (project_root / path).resolve()


def main() -> None:
    args = parse_args()
    project_root = Path(args.project_root).resolve()
    stage2_code_manifest = resolve_against_project_root(Path(args.stage2_code_manifest), project_root)
    stage2_report = resolve_against_project_root(Path(args.stage2_report), project_root)
    output_dir = Path(args.output_dir)
    if not output_dir.is_absolute():
        output_dir = (project_root / output_dir).resolve()

    config = StageConfig(
        stage2_code_manifest=stage2_code_manifest,
        stage2_report=stage2_report,
        project_root=project_root,
        output_dir=output_dir,
    )
    result = run_normalization(config)

    print("Normalization stage complete.")
    print(f"- Files processed: {len(result.metrics)}")
    print(f"- Hotspot references carried forward: {result.total_hotspots}")
    print(f"- Missing files from stage-2 report: {len(result.missing_files)}")


if __name__ == "__main__":
    main()
