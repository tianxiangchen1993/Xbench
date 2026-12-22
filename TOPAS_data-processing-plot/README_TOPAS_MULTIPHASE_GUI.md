# TOPAS Multi-Phase HKL & Rietveld GUI

## Purpose

This tool is designed for a TOPAS refinement containing multiple `str` phases.

For example, a three-phase input can contain the following phases.

1. LiNi0.33Co0.33Mn0.33O2 — R-3m:H
2. Li2MnO3 — C12/m1
3. LiMn2O4 — Fd-3m:2

An input may contain only one final instruction.

Create_hklm_d_Th2_Ip_file(...)

after the third `str`, so the legacy HKL file corresponds to the final LiMn2O4 phase.

The program generates a new INP containing one independent HKL export for each `str`.

## Files

- `topas_multiphase_core.py`
  - INP parsing
  - phase-specific HKL output generation
  - data cleaning
  - CSV export
  - OriginPro-compatible CSV/XLSX bundle export
  - Rietveld plotting

- `topas_multiphase_gui.py`
  - PySide6 desktop GUI

- `topas_report_service.py` / `topas_report_renderer.py`
  - INP/OUT/CIF/profile/HKL reconciliation
  - machine-readable JSON and diagnostics
  - PDF and Excel report rendering

- `topas_report_cli.py`
  - command-line report generation for a complete TOPAS result folder

- `run_topas_multiphase_gui.bat`
  - Windows launcher
  - installs dependencies if they are missing

- `requirements_topas_gui.txt`
  - Python dependencies

- `Li100_codex_work_errors_multiphase_hkl.inp`
  - patched version of the supplied Li100 INP

## Installation

Recommended Python: 3.10-3.13

From Anaconda Prompt / CMD:

```bash
python -m pip install -r requirements_topas_gui.txt
```

or simply double-click:

```text
run_topas_multiphase_gui.bat
```

## Workflow

### A. Prepare TOPAS INP

1. Open the GUI.
2. Select `Li100_codex_work_errors.inp`.
3. Click **Analyze INP**.
4. Confirm that 3 phases are detected.
5. Click **Generate Multi-Phase INP**.

The patched INP will contain:

```text
Create_hklm_d_Th2_Ip_file(Li100_codex_work_errors__P01_LiNi0_33Co0_33Mn0_33O2_hklm_d_Th2_Ip.txt)

Create_hklm_d_Th2_Ip_file(Li100_codex_work_errors__P02_Li2MnO3_hklm_d_Th2_Ip.txt)

Create_hklm_d_Th2_Ip_file(Li100_codex_work_errors__P03_LiMn2O4_hklm_d_Th2_Ip.txt)
```

### B. Run TOPAS

Run the patched INP in TOPAS.

After TOPAS finishes, the directory should contain three separate HKL files.

### D. Generate a reproducible report

For a folder containing `INP`, `OUT`, refined `CIF`, profile, HKL, and
`Summary.csv` files, run:

```bash
python topas_report_cli.py \
  --root tests/fixtures/rietveld \
  --output 01_Report
```

The command writes:

- `report.json` - structured values with source paths;
- `report_diagnostics.csv` - missing, mismatched, and parse-error checks;
- `Rietveld_Report.pdf` - a compact overview with one page per sample;
- `Rietveld_Report.xlsx` - summary, parameters, diagnostics, profiles,
  reflection index, and source paths.

The PDF intentionally omits the full phase HKL appendix by default because
ND reflection files can contain tens of thousands of rows. To request the
complete appendix explicitly, add `--include-reflections`.

The **Folder scan** tab exposes the same workflow through **Generate report**
and **Batch generate reports**. The batch action writes one isolated report
directory per checked candidate under `sample/method/variant`.

### C. Load and clean

The GUI expects:

- `*_X_Yobs.xy`
  - column 1: x
  - column 2: Yobs

- `*_Yobs_Ycalc_and_Difference.txt`
  - column 1: Yobs
  - column 2: Ycalc
  - column 3: Ydiff

- one HKL file for each phase
  - h
  - k
  - l
  - multiplicity
  - d
  - Th2 / exported position
  - Ip

Click:

**Auto-discover profile files**

then:

**Auto-discover HKL files**

then:

**Load & Clean**

## Exported tables

### `<sample>_profile.csv`

```text
x,Yobs,Ycalc,Ydiff
```

This is the continuous diffraction/refinement profile.

### `<sample>_reflections.csv`

```text
phase_index,phase,space_group,2theta,h,k,l,m,d,Ip,plot_x
```

This is the phase-resolved reflection table.

### `<sample>_cleaned_all.csv`

The first eight columns are exactly:

```text
x,Yobs,Ycalc,Ydiff,2theta,h,k,l
```

Additional columns retain phase identity:

```text
phase,row_type,plot_x,d,m,Ip
```

This file is convenient for OriginPro or later Python processing.

### OriginPro export bundle

The **Clean / Plot** tab exposes **Export OriginPro**. It writes three files
next to the loaded profile:

- `<sample>_OriginPro.csv` - UTF-8-SIG merged wide table for OriginPro's
  Single ASCII import;
- `<sample>_OriginPro.xlsx` - `All` merged sheet first, followed by `Profile`
  and one reflection sheet per phase;
- `<sample>_OriginPro_import.txt` - import steps and column-role guidance.

The **Folder scan** tab also exposes **Batch export OriginPro**, which writes
the same three-file bundle under each `sample/method/variant` directory. The
current macOS environment does not include OriginPro's Windows-only COM
automation bridge, so this portable bundle is the supported import path.

## Important note about the supplied Li100 data

The supplied refinements include both XRD and ND inputs. XRD candidates are
identified as `2theta`; ND candidates explicitly state that the experimental
x-axis is already d-spacing and use:

```text
pk_xo = d0 + d1 D_spacing + d2 D_spacing^2;
```

Therefore the GUI plots the phase tick positions against `d` for this dataset.

The raw TOPAS HKL macro column is still preserved as `2theta` in the exported reflection table because that is the requested output header, but for this d-space refinement it should not be interpreted as a physical conventional diffraction 2theta unless a real wavelength-based conversion is performed.

## Current legacy data

Before rerunning the patched INP, only the existing generic HKL file is available. The program intentionally associates that file only with the final phase, LiMn2O4.

After rerunning TOPAS with the patched INP, the GUI should show:

```text
HKL phases loaded: 3/3
```

and the Rietveld plot will show three separate Bragg tick rows.


## Requirements

Use Python 3.10 or later. Set TOPAS_GUI_PYTHON to select an interpreter. The OriginPro export requires OriginPro and its Python integration on Windows. Review the generated diagnostics file for export warnings.
