# SCORE/RM Reengineering Project

This repository is no longer just the upstream HTTPie CLI source tree. It now contains a full software reengineering project that applies the SCORE/RM workflow to HTTPie and produces a certified forward-engineered Rust implementation named `ferrite`.

## Project outcome

- Source system: HTTPie CLI in Python
- Target system: `ferrite` in Rust
- Process completed: SCORE/RM Steps 1 through 8
- Final certification status: `CERTIFIED`
- Release readiness: `APPROVED FOR PUBLISH`

## What was completed

The reengineering work in this repository covers:

1. Encapsulation of the Python baseline and boundary-risk analysis
2. Transformation and control-flow hotspot extraction
3. Normalization of selected hotspot files
4. Interpretation of function purity, state, and side effects
5. Abstraction into domain-level units
6. Causation and requirement traceability generation
7. Regeneration of the system into Rust
8. Certification of the regenerated implementation

## Final measured results

From `reengineering_outputs/final_report/final_report.md`:

- Baseline files: `78`
- Baseline LOC: `9817`
- Rust LOC (`src`): `5004`
- Rust LOC (`src + tests`): `5739`
- Rust modules (`src`): `28`
- Rust modules (`src + tests`): `35`
- Automated tests: `87/87 passing`
- Clippy warnings with `-D warnings`: `0`
- Requirement traceability retention: `22/22`
- P1 requirement coverage: `5/5`
- Release binary size: `9.8M`
- Release SHA-256: `3a9a928f325ff6c69843c3128bb90d4b1d8873391aede7a29da68ebcfe993386`

## Improvement summary

- LOC reduction from Python baseline to Rust source: `49.03%`
- LOC reduction including tests: `41.54%`
- Module/file reduction from `78` baseline files to `28` Rust source modules: `64.10%`

## Repository structure

### Original baseline source

- `httpie/` — original Python codebase used as the reengineering baseline

### Reengineering deliverables

- `reengineering_outputs/1_encapsulation/`
- `reengineering_outputs/2_transformation/`
- `reengineering_outputs/3_normalization/`
- `reengineering_outputs/4_interpretation/`
- `reengineering_outputs/5_abstraction/`
- `reengineering_outputs/6_causation/`
- `reengineering_outputs/7_regeneration/`
- `reengineering_outputs/8_certification/`
- `reengineering_outputs/final_report/`

The project scope used for reengineering was the Python source under `httpie/`. Supporting upstream folders such as `tests/`, `docs/`, and `extras/` were excluded from the analyzed scope and have been removed from this cleaned project version.

### Canonical regenerated code

- `reengineering_outputs/7_regeneration/code/httpie-rust/`

This is the main regenerated Rust implementation and the primary code artifact of the project.

## Key report files

- `reengineering_outputs/final_report/final_report.md` — final project summary
- `reengineering_outputs/final_report/traceability_matrix.txt` — final requirement traceability
- `reengineering_outputs/final_report/before_after_quantification.txt` — quantified improvement summary
- `reengineering_outputs/8_certification/certification_report.txt` — final certification decision
- `reengineering_outputs/final_report/artifacts_manifest.txt` — artifact inventory

## Certification evidence

The final certification stage reports the following gates as passed:

- `cargo fmt --all`
- `cargo clippy -- -D warnings`
- `cargo build --release`
- `cargo test --all`
- Requirement traceability check
- P1 coverage check

## Important note

`reengineering_outputs/7_regeneration/improved_code/` is intentionally a placeholder and not the canonical implementation. Use `reengineering_outputs/7_regeneration/code/httpie-rust/` as the authoritative regenerated codebase.

## Recommended entry point

If you want to review the completed work quickly, start with:

1. `reengineering_outputs/final_report/final_report.md`
2. `reengineering_outputs/8_certification/certification_report.txt`
3. `reengineering_outputs/7_regeneration/code/httpie-rust/`
