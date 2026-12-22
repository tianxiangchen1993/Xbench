# XAFS Plotter

A clean XAFS analysis pipeline for real project data.

The rebuilt project intentionally does not ship bundled datasets. It scans a
user-provided data directory, extracts common XAFS exports, creates quick-look
figures, and writes a Markdown report plus a CSV artifact manifest.

The desktop GUI also includes a native WT-EXAFS workspace adapted from
[wtEXAFS 0.2.1](https://github.com/Himmelspol/wtEXAFS). It can read Athena
`marked.chik3` data, calculate Morlet or Cauchy transforms, write the compatible
`wt_marked_MULTIPLE.txt` table, and preview the k-R map without leaving the app.

## Install

```bash
python -m pip install -r requirements.txt
```

## Quick Start

```bash
python run_workflow.py --config config.yaml
```

The default configuration reads from `input/` and writes to `output/`.

To start the desktop GUI from source, either double-click
`run_xafs_plotter.bat` on Windows or run:

```bash
python xafs_gui.py
```

`run_xafs_plotter.bat` picks the active Conda environment's Python if there is
one, then `py -3`, then `python` from `PATH`, and refuses to guess: if the GUI
cannot start it prints the real error, names the package that failed to import,
and gives the exact `pip install` command for the interpreter it used. Run
`python xafs_gui.py` directly to see the same diagnosis without the batch file.

Open **Project** first and choose the data and output folders. **Run Analysis**
and **Open Report** are located in **Settings**. Open **WT-EXAFS** in the
sidebar, choose `marked.chik3` (or use the selected
scanned sample), review the automatically detected columns, and click
**Run WT-EXAFS**. Because `.chik3` is already k3-weighted, keep
**Additional k-weight** at `0` unless another weighting is intentionally needed.

For a full Unicode end-user manual, see `docs/USER_GUIDE.md`.

## Windows Packaging

The default PyInstaller spec creates a folder-based build:

```bash
python -m PyInstaller XAFS-Plotter.spec
```

Distribute the whole `dist/XAFS-Plotter/` folder, including `_internal/`.
Copying only `XAFS-Plotter.exe` to another computer will not include the bundled
Python runtime and dependencies.

For a single-file portable executable, build:

```bash
python -m PyInstaller XAFS-Plotter-OneFile.spec
```

Then distribute `dist/XAFS-Plotter-portable.exe`.

OriginPro export is collected into the executable at build time. If `originpro`
is installed after an exe was already built, rebuild and redistribute the exe;
the old exe will not see packages installed into a separate Conda/base Python.

## CLI

```bash
python -m xafs_software scan --config config.yaml
python -m xafs_software run --config config.yaml
python -m xafs_software run --config config.yaml --origin
python -m xafs_software run --config config.yaml --origin-only
python -m xafs_software wt input/SampleA/marked.chik3
python -m xafs_software init-config --path config.yaml
```

The `wt` command auto-detects the k and chi(k) columns and writes the result next
to the input. Columns can also be selected explicitly with one-based numbers:

```bash
python -m xafs_software wt marked.chik3 --k-column 1 --chi-columns 3 4
```

`--origin` generates an optional OriginPro project at
`output/origin/xafs_project.opju` when OriginPro and the `originpro` Python
package are available, alongside the usual figures and report. The GUI exposes
the same option as the **Include OriginPro project during analysis** checkbox.

### One source of truth for how curves look

`xafs_software/style.py` holds every value that decides how a curve is drawn --
axis ranges, tick spacing, the curve palette, and the k-weight-dependent axis
labels. The exported figures, the in-app preview, and the OriginPro export all
read from it, so the same data is drawn the same way in all three.

- `plots.k_range` / `plots.r_range` set the k and R axis ranges everywhere
  (k-space, R-space, fit plots, wavelet maps, and the Origin graphs).
  `wt_k_min` / `wt_k_max` / `wt_r_min` / `wt_r_max` override them for the
  wavelet maps only.
- Curves cycle through matplotlib's *Paired* palette in the same order in every
  output; fit plots use red open circles for the data (`#D62728`), a blue
  line for the fit (`#1F77B4`), and grey for the residual (`#7F7F7F`).
- Axis labels follow the k weighting. The weight comes from the file name
  (`.chik3` / `.k3` is k3, `.chik2` / `.k2` is k2, `-k2.rmag` is the R-space
  transform of a k2 fit) or the `Artemis.output_kweight` header, and
  `plots.k_weight` is only the fallback for files that do not encode one.
  The k-space x axis is always k itself (A^-1); the y axis carries the
  weight (k^2 chi(k) in A^-2, k^3 chi(k) in A^-3), and R-space magnitude
  units follow the transform (A^-3 for k2, A^-4 for k3). A sample exported
  at both weights (for example `Sample0-1.k2` next to `Sample0-1.k3`, with
  `Sample0-1-k2.rmag` / `Sample0-1.rmag`) is plotted as two datasets,
  `Sample0-1-k2` and `Sample0-1-k3`, never collapsed into one.

The wavelet contours in the Origin project use the same colour map as the
exported figures. The matplotlib colormap named by `plots.wt_cmap` (the **WT
PALETTE** setting in the GUI) is written out as a JASC palette named
`XAFS_<colormap>.pal` into `<Origin User Files>\Palettes\` and applied to every
WT contour, and the colour levels run from zero to each column's maximum exactly
as matplotlib fills them. If the palette cannot be installed, the export falls
back to Origin's built-in *Maple* palette and records a warning.

The Origin project also contains merged panel graphs (config
`origin.merged_panels`, on by default): an EKR graph per sample with XANES,
k-space, and R-space side by side, one WT grid graph with every dataset
labelled by sample name, and an EXAFS fit graph per sample with k-space and
R-space pairs per dataset. Each panel is an editable layer on a white page.
For regular WT grids, the project stores both the source XYZ worksheet and
the editable matrix used by the graphs. No resampling is applied.

`--origin-only` and **Export Origin Project + Merged PNGs** generate the project
and ready-to-use RGB images without generating the analysis report or LCF tables.
Both this mode and `--origin` export each merged Origin page at `plots.dpi` into
`output/origin/merged_png/`. Set `origin.export_merged_png: false` to keep the
editable graphs without the extra PNGs. The default configuration sets
`origin.merged_r_range` to [0, 6] Å for EKR and fit panels. Remove that entry
to use the shared R range. A fit with only one available space fills the page.

Legacy entry points are kept as wrappers:

```bash
python run_workflow.py --config config.yaml
python xafs_workflow.py --config config.yaml
```

## Input Layout

Place each real sample in its own folder under the configured `data_root`.
The scanner recognizes common files such as:

- `marked.nor`
- `marked.nder` or `marked.der` (first-derivative XANES; Athena writes either)
- `marked.chik3`, `.chik2`, `.chik1`, `.chik`, or `.chi` (the highest k
  weighting present is the one used for sample metrics)
- `marked.chir_mag`
- `*.k2` and `*.k3` (Artemis k-space fit exports, either or both weights)
- `*.rmag` and `*-k2.rmag`
- `*.rre` and `*-k2.rre`
- `*.lcf`
- `wt_marked_MULTIPLE.txt`
- fitting parameter CSV files
- Athena LCF sequence workbooks named `*lcf_sequence*.xls*`

Files are accepted with or without their Athena/Artemis `#` header block. A
file whose header has been stripped is read with the same column layout it
would have had: the x axis (`k`, `energy`, or `r`) is taken from the file
extension, an Athena companion energy column is detected from its values, and
the remaining columns become `col3`, `col4`, ... Row counts, axis assignment,
and the set of plotted curves are identical either way, so the same data
imports into OriginPro the same way. Only the individual sample names differ,
because a stripped file no longer contains them.

## Outputs

- `output/reports/xafs_report.md`
- `output/reports/artifact_manifest.csv`
- `output/figures/*_overview.png`
- `output/tables/*_lcf_summary.csv` and `output/figures/*_LCF_*.png` when LCF files are present
- `output/origin/xafs_project.opju` when OriginPro export is enabled
- `output/origin/merged_png/*.png` for the merged Origin pages
- `output/WT/wt_marked_MULTIPLE.txt` and
  `output/WT/wt_marked_MULTIPLE_parameters.json` from the GUI WT module

The GUI overwrites the same WT TXT/JSON files when parameters are changed and
the transform is run again. Figures are exported only when **Export Figure** is
clicked, avoiding an expensive duplicate render after every calculation.

## Design

See `docs/DESIGN.md` for the new architecture and scope.

## License

This integrated distribution is licensed under GPL-3.0-or-later. The WT
implementation is adapted from wtEXAFS 0.2.1 by Zhihang Ye; see `LICENSE` and
`THIRD_PARTY_NOTICES.md`.
