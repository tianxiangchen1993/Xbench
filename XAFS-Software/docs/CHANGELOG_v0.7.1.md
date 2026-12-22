# XAFS Plotter v0.7.1

## GUI workflow

- The application name is XAFS Plotter throughout the interface.
- Navigation is limited to Project, WT-EXAFS, Results, Settings, and Logs.
- Beginner mode is enabled by default and guides data selection, output
  selection, scanning, settings/analysis, and result review.
- Run Analysis and Open Report are located in Settings.
- The WT page no longer exposes a Show/View Result action.
- Open Report prefers DOCX, PPTX, or PDF before Markdown, preventing Windows
  from opening VS Code merely because `.md` is associated with it.

## WT-EXAFS saving and performance

- GUI WT runs automatically create `<selected output>/WT`.
- Re-running the same input overwrites its TXT and JSON sidecar atomically.
- Automatic high-resolution PNG generation is disabled in the GUI; Export
  Figure remains available on demand.
- WT completion no longer triggers a hidden Results rescan and duplicate plot.
- WT map preview uses a lightweight rasterized mesh and releases old figures.
- Normal grids use direct convolution; high-resolution grids automatically use
  a bounded-memory batched FFT with legacy numerical alignment.

## Verification

- Original pipeline tests: 29 passed.
- WT numerical and overwrite tests: 6 passed.
- GUI placement/branding contract tests: 4 passed.
- Headless five-page GUI build smoke test: passed.
- Maximum observed direct/FFT numerical difference: approximately 3e-16.
