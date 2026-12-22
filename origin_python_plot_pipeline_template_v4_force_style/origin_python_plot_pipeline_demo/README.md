# OriginPro + External Python Scientific Plotting Demo

This is a minimal workflow for:

```text
External Python script
  ↓
Read raw data
  ↓
Clean with pandas
  ↓
Preview with matplotlib
  ↓
Choose style
  ↓
Start OriginPro with originpro package
  ↓
Import clean data into worksheet
  ↓
Apply Origin graph template
  ↓
Save .opju
  ↓
Export publication figures
```

## Folder Structure

```text
origin_python_plot_pipeline_demo/
├── raw_data/
├── clean_data/
├── styles/
├── origin_templates/
├── preview_figures/
├── origin_projects/
├── metadata/
└── scripts/
```

## Step 1: Clean Raw Data

```bash
python scripts/01_clean_data.py
```

Outputs:

```text
clean_data/*.csv
metadata/*.json
```

## Step 2: Generate Matplotlib Preview Figures

Install dependencies:

```bash
pip install pandas matplotlib pyyaml
```

Run:

```bash
python scripts/02_preview_styles.py
```

Outputs:

```text
preview_figures/*.png
preview_figures/*.pdf
```

## Step 3: Generate OriginPro Project

Requirements:

```text
Windows
OriginPro 2021 or newer
Valid OriginPro license
originpro Python package
```

Install:

```bash
pip install originpro pandas pyyaml
```

Run:

```bash
python scripts/03_generate_origin_project.py
```

Outputs:

```text
origin_projects/*.opju
origin_projects/*.png
origin_projects/*.pdf
```

## Notes

- Python is used for data cleaning, batch processing, and preview.
- OriginPro is used for the final editable project file.
- The final `.opju` file should remain editable in OriginPro.
- Put your real Origin graph templates into `origin_templates/`.


## OriginPro Executable Path

Your OriginPro path has been added to:

```text
config_origin.json
```

Current value:

```json
{
  "origin_exe_path": "C:/Program Files/OriginLab/Origin2021/Origin64.exe",
  "show_origin": true,
  "close_origin_after_finished": false
}
```

On Windows, run:

```bash
python scripts/03_generate_origin_project.py
```

The script will:

1. Check whether `Origin64.exe` exists.
2. Start OriginPro from that exact path.
3. Use `originpro` to create worksheet and graph.
4. Save `.opju`.
5. Export `.png` and `.pdf`.


## Troubleshooting if `.opju` is not generated

Run the connection test first:

```bash
python scripts/00_test_origin_connection.py
```

If this fails, the problem is not the dataset. It means external Python cannot control OriginPro.

Common causes:

1. `originpro` is not installed in the same Python environment.
2. OriginPro 2021 is not activated or asks for a license prompt.
3. Origin COM automation is not registered correctly.
4. Python is not running on Windows.
5. The script is using pandas column Long Names instead of Origin short column names.

This package now plots with Origin short column names:

```text
A = X
B = Data / Experiment
C = Fit / Calculated
D = Difference
```

The log file is written to:

```text
logs/origin_generation_log.txt
```


## Template v3: Use Existing Origin `.otpu` Templates

Run:

```bash
python scripts/03_generate_origin_project_template_v3.py
```

The template paths are configured in `config_origin.json`.

Important mapping:

```text
pdf_fit        -> G(r)-fitting.otpu
xrd_refinement -> SXRD-fitting.otpu
```

Do not use the G(r) template for XRD data, otherwise the graph will look wrong and the axis label will become `r (Å)`.
