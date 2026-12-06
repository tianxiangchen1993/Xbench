# XBench Design & Architecture Judgment

> Mechanical constraints (layer dependency direction, optional-dependency isolation, theme token schema, 4 px spacing, PDF suffix boundaries, sniffer idempotency & NUL rejection, public API boundaries) are enforced automatically by `tests/test_architecture_and_design_enforcement.py` and `scripts/ci_check.py`. This document retains only irreducible architectural and aesthetic judgment.

## 1. Platform Architecture Philosophy
- **Open registries over closed enums**: `xbench_core` owns the universal `Signal` / `Axis` / `Recipe` / `Dataset` model and open extension points (`register_axis`, `register_technique`, `register_kind`, `register_sniffer`, `register_step`, and `[project.entry-points."xbench.plugins"]`). New spectroscopy/diffraction techniques (e.g. XPS, Raman) belong in external plugin packages using those registries — never hardcoded into `xbench_core` enums or `xbench_app`.
- **Honest scientific provenance**: Every processing step operates on `Signal` along an explicit `axis` (supporting 1-D and N-D, ascending or descending coordinates), preserves `Axis.reversed`, units, metadata, and provenance, and handles uncertainty (`Signal.sigma`) honestly — either propagating analytically or dropping `sigma` with an explicit `HistoryEntry.notes` explanation. Never silently fabricate uncertainties or swallow invalid/degenerate numerical inputs.
- **Zero-dependency core**: `xbench_core` and technique plugins must run on bare Python + `numpy` (lab Windows PCs may lack Qt, `scipy`, `h5py`, `pyyaml`, or `originpro`).

## 2. Desktop UI Aesthetic Judgment
- **Editorial scientific instrument**: Calm, light-first, monochrome-plus-one-accent desktop workbench — no marketing gradients, no decorative badges, no web-engine chrome.
- **Explicit actions over hidden magic**: Keep primary actions obvious and reversible; never mutate lab data files in place or trigger silent exports on folder changes.
