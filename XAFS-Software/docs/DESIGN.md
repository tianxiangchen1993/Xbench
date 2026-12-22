# Design

## Goals

- Use real user data only; no bundled datasets.
- Keep the core pipeline independent from OriginPro and PowerPoint.
- Make each step easy to test from the command line.
- Preserve compatibility wrappers for old entry point filenames.

## Architecture

- `xafs_software.discovery` finds sample folders and known XAFS file roles.
- `xafs_software.readers` reads CSV and whitespace-delimited scientific tables.
- `xafs_software.analysis` extracts lightweight metrics.
- `xafs_software.plots` writes quick-look overview figures.
- `xafs_software.lcf` parses Athena LCF outputs and writes LCF summaries and figures.
- `xafs_software.wavelet` reads Athena chi(k) exports, adaptively chooses direct
  or batched FFT Morlet/Cauchy transforms, and writes wtEXAFS-compatible data on
  deterministic overwrite-safe paths.
- `xafs_software.origin_project` optionally writes OriginPro project files.
- `xafs_software.report` writes the Markdown report, Word (.docx) report, and artifact manifest.
- `xafs_software.utils` holds shared name-normalization and filename helpers.
- `xafs_software.gui.wavelet` provides the dedicated background-calculation and
  interactive WT preview workspace.
- The five user workspaces are Project, WT-EXAFS, Results, Settings, and Logs.
- Beginner mode guides folder selection and scanning; analysis/report actions
  remain in Settings so parameters are reviewed before execution.
- `xafs_software.cli` exposes `scan`, `run`, `wt`, and `init-config`.

## Scope Changes Since the First Rebuild

- Word (.docx) report generation was originally a non-goal but is now a core
  feature (standard and Structured layouts in `report.py`), driven by real reporting
  needs. See `docs/REPORT_FORMAT.md`.
- Athena LCF parsing/plotting shipped in `lcf.py` (enabled via the `lcf`
  section of `config.yaml`).
- wtEXAFS-compatible forward wavelet calculation is integrated as a portable,
  GUI-independent numerical core with GUI and CLI adapters.

## Deliberate Non-Goals

- No bundled sample data.
- No automatic PPTX generation.
- No hard dependency on OriginPro at install time.

OriginPro automation is kept as an optional adapter so the core pipeline remains
testable without OriginPro.
