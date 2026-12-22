# OriginPro Scientific Plotting Skill v6 Real Data Pipeline

This version turns the previous demo-only skill into a real-data folder pipeline for chemistry/materials/catalysis plotting.

## Quick self-check

```bat
python scripts\run_skill_self_check.py
```

## Process a real PDFget / total scattering data folder

```bat
python scripts\run_full_data_folder_pipeline.py --data-dir "data"
```

Optional:

```bat
python scripts\run_full_data_folder_pipeline.py --data-dir "path\to\data" --out-dir "path\to\output_full_pipeline"
```

## Output strategy

For PDFget data, the skill creates one main Origin project per sample:

```text
{sample}_PDFget_IQ_SQ_FQ_GR.opju
```

This project contains IQ, SQ, FQ, GR, Lorch GR, qmax comparison, Lorch comparison, and G(r) zoom pages.

For raw diffraction `.xy/.xye`, it creates a separate project only if raw files exist:

```text
{sample}_XYE_raw_diffraction.opju
```

## PowerPoint embedded Origin object export

```bat
python scripts\origin_to_powerpoint_embedded.py --opju path\to\project.opju --out path\to\output.pptx
```

This inserts Origin graphs as editable embedded Origin objects.
