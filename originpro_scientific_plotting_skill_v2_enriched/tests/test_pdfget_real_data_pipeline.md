# PDFget Real Data Pipeline Test

Run:

```bat
python scripts\run_full_data_folder_pipeline.py --data-dir "path\to\data"
```

PASS if:

1. `clean_csv/` is generated.
2. `previews/individual/` is generated.
3. `previews/combined/` is generated.
4. `reports/run_full_pipeline_report.json` is generated.
5. Origin project strategy is one PDFget project and optional one XYE project.
