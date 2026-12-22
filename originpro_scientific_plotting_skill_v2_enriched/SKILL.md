# OriginPro Scientific Plotting Skill

Use this skill to convert chemistry, materials science, catalysis, total scattering, spectroscopy, diffraction, electrochemistry, porosity, thermal analysis, catalytic performance, and DFT data into:

```text
raw data folder
→ clean csv
→ preview figures
→ editable OriginPro .opju
→ png/pdf exports
→ editable PowerPoint embedded Origin objects
→ run report
```

## Core principle

Python is the deterministic data and layout engine.
OriginPro is the editable publication figure engine.
PowerPoint is the project-level figure management container.

Do not rely on `.otp` or `.otpu` templates as the primary logic. Use explicit plot profiles, style rules, axis rules, grouping rules, and export rules.

## Standard workflow

```text
raw data
→ pandas cleaning
→ detect profile
→ preprocess data
→ matplotlib preview
→ OriginPro workbook + graph + .opju
→ export png/pdf
→ optional PowerPoint embedded Origin object
```

## Required real-data entry point

For a real data folder, run:

```bat
python scripts\run_full_data_folder_pipeline.py --data-dir "path\to\data"
```

For the current PDFget / total scattering case:

```bat
python scripts\run_full_data_folder_pipeline.py --data-dir "data"
```

The pipeline must not be demo-only. It must process the actual input folder.

## Verification

Run this from the skill root:

```bat
python scripts\run_skill_self_check.py
```

The self-check validates:

1. YAML files parse.
2. Required real-data scripts exist.
3. Demo data can be generated.
4. Demo previews can be generated.
5. The PDFget folder pipeline entry point is available.

## Supported profile families

### PDFget / Total scattering

- `PDF_IQ`
- `PDF_SQ`
- `PDF_FQ`
- `PDF_GR`
- `PDF_GR_LORCH`
- `PDF_GR_ZOOM`
- `PDF_Q_SPACE`
- `PDFGET_TOTAL_SCATTERING_FOLDER`

### Structure / diffraction

- `XRD_STACKED`
- `XRD_REFINEMENT`
- `PDF_FIT_REFERENCE`

### Spectroscopy

- `XPS_FIT`
- `XANES_STACKED`
- `EXAFS_R_FIT`
- `RAMAN_STACKED`
- `FTIR_STACKED`
- `UVVIS_DRS`

### Porosity / adsorption

- `BET_ISOTHERM`
- `PORE_SIZE_DISTRIBUTION`

### Electrochemistry

- `LSV_POLARIZATION`
- `CV_CURVES`
- `EIS_NYQUIST`
- `TAFEL_PLOT`

### Thermal / programmed methods

- `TGA_DTG`
- `TPD_TPR_STACKED`

### Catalytic performance

- `CATALYSIS_TIME_PROFILE`
- `RECYCLING_TEST`
- `GROUPED_BAR_COMPARISON`
- `KINETIC_ARRHENIUS`

### DFT / theory

- `DOS_PDOS`
- `FREE_ENERGY_DIAGRAM`

---

# PDFget / Total Scattering Folder Pipeline

The skill must support direct batch processing of a real data folder containing PDFget-style output files.

Supported extensions:

```text
.iq        → I(Q)
.sq        → S(Q)
.fq        → F(Q)
.gr        → G(r)
.lorch.gr  → G(r) with Lorch window
.xy/.xye   → raw diffraction / PDFget input data
```

The pipeline must:

1. Scan the input data folder.
2. Detect data type from extension and filename.
3. Extract sample name.
4. Extract qmax from names such as `qmax15`, `qmax20`, `qmax25`, `qmax30`.
5. Read two-column numeric data while ignoring comments and blank lines.
6. Export clean CSV files.
7. Generate individual matplotlib previews.
8. Generate combined comparison previews.
9. Generate OriginPro `.opju` files if OriginPro is available.
10. Export publication PNG/PDF figures if OriginPro is available.
11. Insert Origin graphs into PowerPoint as editable embedded Origin objects if PowerPoint is available.
12. Write a complete `run_full_pipeline_report.json`.

## PDFget Origin project strategy

Do not create one Origin project per plot. That creates too many projects and makes editing difficult.

Use this project strategy:

```text
origin_projects/
├── {sample}_PDFget_IQ_SQ_FQ_GR.opju
└── {sample}_XYE_raw_diffraction.opju
```

### `{sample}_PDFget_IQ_SQ_FQ_GR.opju`

This single Origin project contains all PDFget post-processing results:

- I(Q)
- S(Q)
- F(Q)
- G(r)
- Lorch G(r)
- qmax comparisons
- Lorch vs non-Lorch comparisons
- G(r) zoom plots

Recommended graph pages:

```text
1. I(Q) qmax comparison
2. S(Q) qmax comparison, with y = 1 reference line
3. F(Q) qmax comparison, with y = 0 reference line
4. G(r) qmax comparison
5. G(r) Lorch qmax comparison
6. G(r) normal vs Lorch qmax15
7. G(r) normal vs Lorch qmax20
8. G(r) normal vs Lorch qmax25
9. G(r) normal vs Lorch qmax30
10. G(r) zoom 1–6 Å
11. G(r) zoom 1–10 Å
12. G(r) long range 10–30 Å
```

### `{sample}_XYE_raw_diffraction.opju`

This separate Origin project is only for raw diffraction / PDFget input data:

- `.xy`
- `.xye`
- raw diffraction pattern
- background / corrected intensity if present

If no `.xy` or `.xye` files are present, do not create an empty XYE project.

## PDFget PowerPoint strategy

PowerPoint outputs should follow the same project split:

```text
powerpoint/
├── {sample}_PDFget_IQ_SQ_FQ_GR_embedded.pptx
└── {sample}_XYE_raw_diffraction_embedded.pptx
```

Each PowerPoint file must contain editable Origin embedded objects, not static images, when OriginPro/PowerPoint OLE export is requested and available.

## PDFget expected output structure

```text
output_full_pipeline/
├── clean_csv/
│   ├── iq/
│   ├── sq/
│   ├── fq/
│   ├── gr/
│   ├── gr_lorch/
│   └── xye/
├── previews/
│   ├── individual/
│   └── combined/
├── origin_projects/
│   ├── {sample}_PDFget_IQ_SQ_FQ_GR.opju
│   └── {sample}_XYE_raw_diffraction.opju
├── exported_figures/
│   ├── PDFget_IQ_SQ_FQ_GR/
│   └── XYE_raw_diffraction/
├── powerpoint/
│   ├── {sample}_PDFget_IQ_SQ_FQ_GR_embedded.pptx
│   └── {sample}_XYE_raw_diffraction_embedded.pptx
└── reports/
    └── run_full_pipeline_report.json
```

## PDFget plot rules

Use these default conventions:

```text
I(Q): x = Q (Å⁻¹), y = I(Q)
S(Q): x = Q (Å⁻¹), y = S(Q), reference line y = 1
F(Q): x = Q (Å⁻¹), y = F(Q), reference line y = 0
G(r): x = r (Å), y = G(r), reference line y = 0
```

For qmax comparisons:

- Use overlay mode by default.
- Do not normalize physical quantities unless using a visual-only Q-space overlay preview.
- Keep clean white background.
- Use black axes.
- Use clear legend labels such as `qmax15`, `qmax20`, `qmax25`, `qmax30`.
- Put legends outside right or in sparse regions.
- Use 300 dpi or higher for preview PNG.
- For G(r), generate full and zoom views:
  - 0–30 Å
  - 1–6 Å
  - 1–10 Å
  - 10–30 Å

---

# OriginPro graph requirements

For fitting profiles:

```text
one graph
one layer
one group
group edit mode = Independent
data / fit / residual use independent style
```

For stacked spectra:

```text
normalize if requested
apply vertical offset
legend outside right unless reference says otherwise
```

For electrochemistry and adsorption:

```text
do not normalize unless explicitly requested
preserve absolute physical quantities
```

For PowerPoint:

```text
insert graph as editable Origin OLE embedded object
not static picture
```

---

# Built-in validated reference: PDF_FIT_REFERENCE

`PDF_FIT_REFERENCE` requires:

```text
r, data, fit, diff., diff_shifted
```

Only `diff_shifted` may be plotted. Raw `diff.` must be preserved but not plotted.

The expected axis behavior is:

```text
full rectangular frame
bottom axis ticks only
top / left / right lines shown but ticks hidden
```

PASS requires:

1. Data detected as `PDF_FIT_REFERENCE`.
2. `diff_shifted` created.
3. Raw `diff.` not plotted directly.
4. Residual located in the bottom region.
5. One Origin layer.
6. Data, fit, and residual grouped.
7. Group edit mode is `Independent`.
8. Legend is borderless.
9. `.opju`, `.png`, and `.pdf` exported when Origin is available.

---

# PowerPoint embedded Origin object export

Validated workflow:

```text
Origin .opju
→ locate graph pages with op.graph_list("p", True)
→ copy graph to clipboard as Origin OLE object
→ PowerPoint Shapes.PasteSpecial(DataType=10)
→ save .pptx
→ double-click PPT graph opens OriginPro
→ edit graph in OriginPro
→ Update Destination Application / Exit and Return to PowerPoint
→ PPT updates successfully
```

Manual validation for this workflow has passed.


## v7 Origin export fix

`exported_figures/` and `powerpoint/` must not remain empty after a full non-skipped run.

The previous v6 scaffold could create workbooks and an `.opju` file without actual graph pages. That caused:

```text
No Origin graph pages found in the OPJU file.
```

The fixed rule is:

```text
generate_origin_pdfget_project.py
→ create Origin worksheets
→ create actual Origin graph pages with op.new_graph()
→ add qmax comparison plots
→ export every graph page to exported_figures/
→ save .opju
→ PowerPoint embeds those actual graph pages
```

Also avoid Windows console Unicode failure by printing JSON with `ensure_ascii=True` and by setting `PYTHONIOENCODING=utf-8` in the pipeline runner.
