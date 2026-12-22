# XAFS Software — Work Plan (2026-07-03)

## Where the project stands

Late Beta, and further along than the 2026-05-22 `product_review.md` recorded. Since that review, ~3,900 lines were added (all **uncommitted** — last commit is 2026-05-22):

**Done since the review**
- Word report export (`report.py`, standard + Structured-style layouts via python-docx) — was a "non-goal", now implemented
- Athena LCF parsing/plotting/export (`lcf.py`, 635 lines) — a Phase 3 roadmap item, delivered early
- `utils.py` consolidation of duplicated `normalize_name`/helpers — Phase 1 item done
- Plot params in config (`k_range`, `r_range`, `k_weight`, `wt_cmap`, dpi 600)
- GUI reworked (1,710 → 3,098 lines); hardcoded placeholders (Cu Foil / Si(111)) removed
- Docs: `USER_GUIDE.md` (Unicode manual), `REPORT_FORMAT.md`, `INPUT_FORMAT.md` updates
- PyInstaller specs (folder + one-file portable) with working builds in `dist/`
- Tests grown 11 → 26; **all 26 pass** (verified today)

**Still open from the review**
- GUI monolith (now 3,098 lines, 142 functions — worse than before)
- No `logging` (still print/custom log), no `pyproject.toml`, no CLI `--version`
- No CI/CD; no unit tests for `lcf.py` / `report.py` specifically
- `DESIGN.md` still lists Word export as a non-goal — now stale

---

## P0 — Protect the work (this week)

1. **Commit the uncommitted ~3,900 lines** in logical chunks: (a) utils + core module updates, (b) lcf.py + tests, (c) report.py Word export, (d) GUI rework, (e) packaging specs + docs. Then tag (e.g. `v0.9.0`).
2. **cloud storage + git conflict**: a `.git/index.lock` couldn't be removed and `.codegraph` is cloud-only, which broke pytest collection today. Either move the repo out of cloud storage (push to GitHub, keep cloud storage as backup only) or add `.git/`, `.venv-*`, `build/`, `dist/`, `.pytest_cache/`, `.codegraph/` to cloud storage exclusions. This is the single biggest data-loss risk.
3. **Update `DESIGN.md`**: Word report is now in scope; record LCF as shipped.

## P1 — Pay down debt before it compounds (1–2 weeks)

4. **Split `xafs_gui.py`** into `xafs_software/gui/` (app / dashboard / plot_setup / results / logs / workers). Do this *before* adding more GUI features — every new feature makes the split harder.
5. **Unit tests for `lcf.py` and `report.py`** (regex parsers, Word doc structure) — these are the newest, least-tested, most report-critical code.
6. **`pyproject.toml` + `logging` + CLI `--version`** — small, mechanical, do in one pass.
7. Remove or rename `_add_structured_analysis_placeholder` in `report.py` — decide whether the analysis-text section gets real content (see P3.11).

## P2 — Usability & distribution (2–4 weeks)

8. **Progress indication** for scan/run/origin tasks in GUI (currently just "Running…").
9. **CI on GitHub Actions**: pytest + lint on push; PyInstaller build on tag. Requires P0.2 (repo on GitHub).
10. **Release checklist doc**: how to build, test, and package the portable exe reproducibly (currently only in your head).

## P3 — Scientific value (1–2 months, as research needs dictate)

11. **LLM-assisted analysis text** for the report placeholder sections (XANES/EXAFS/WT interpretation per sample).
12. **Model-free metrics**: Δr, segmented R-factor in `analysis.py`.
13. **Batch comparison reports**: multi-sample / operando series difference plots + stats — directly serves your operando workflows.
14. **i18n (/EN toggle)** if distributing beyond the group; skip if internal-only.

---

## Decisions to make (blocking items marked)

| Decision | Blocks | Suggestion |
|---|---|---|
| Move git repo out of cloud storage? | P0.2, P2.9 | Yes — GitHub private repo |
| Version number for first tag | P0.1 | v0.9.0 (pre-GA) |
| Structured report style: keep both layouts or converge? | P1.7 | Keep both if two audiences exist |
| Distribute beyond group this year? | P3.14 | Defers i18n if no |

## Suggested order of execution

Week 1: P0.1–0.3 → Week 2–3: P1.4–1.7 → Week 4+: P2, then P3 items pulled in by actual research deadlines (beamtime reports first).
