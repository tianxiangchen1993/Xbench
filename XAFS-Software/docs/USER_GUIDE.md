# XAFS Plotter guide

## Prepare a run

1. Install the dependencies in requirements.txt. Open `run_xafs_plotter.bat` on Windows or run `python xafs_gui.py` in the installation directory.
2. Put the exports for each sample under a separate private data folder. Preserve file extensions and use a common sample stem for matching k-space and R-space files. Consult [INPUT_FORMAT.md](INPUT_FORMAT.md) for supported column layouts.
3. Select the data and output folders. Review the scan, sample assignments, element, edge and any missing files. The default command-line configuration reads `input` and writes `output`.
4. Select the plots and check axis ranges, weights, normalization, legends and reference curves. Verify input data, uncertainties and fitted paths when interpreting a fit.

## Settings

| Setting | Meaning |
| --- | --- |
| project.data_root, project.output_root | Input collection and destination |
| plots.dpi, plots.k_range, plots.r_range | Image resolution and visible ranges |
| wavelet_transform | Transform family, ranges and compatibility options |
| wavelet_transform.k_weight | Extra k weighting. Use 0 when the selected input is already weighted as desired |
| lcf.enabled, lcf.label_mode | Linear combination fit processing and sample labels |
| origin.enabled, origin.filename | Optional native project output |

Use the wavelet workspace to review the input signal and transform parameters before calculating the map. Compare sample and reference transforms on matching scales. When using a preweighted file such as marked.chik3, check that an extra weight has not been applied.

## Reports and export

Run `python run_workflow.py --config config.yaml` from this folder for the configured pipeline. The reporting directory contains the report, an artifact manifest and diagnostic output. See [REPORT_FORMAT.md](REPORT_FORMAT.md) for the optional structured Word report. Review the methods and any analysis prompts against the actual experiment. The generated report is a starting point for scientific review.

Native graph creation needs a compatible Windows installation of OriginPro. Check the reopened project for missing layers, incorrect units, unexpected autoscaling and mismatched sample names. Keep local inputs, exported projects, metadata and logs private.
