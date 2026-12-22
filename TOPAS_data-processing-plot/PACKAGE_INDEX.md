# TOPAS package

| Component | Responsibility |
| --- | --- |
| run_topas_multiphase_gui.bat | Windows launcher and interpreter selection |
| topas_multiphase_gui.py | Main desktop interface |
| topas_multiphase_core.py | Phase parsing, HKL preparation and plotting |
| topas_folder_discovery.py | Batch discovery, completeness and duplicate handling |
| topas_out_parser.py | Refinement metrics and standard uncertainties |
| topas_report_service.py | Report assembly and data checks |
| topas_origin_compat.py | Origin template lookup and compatibility checks |

The example scripts use the current working directory. Prepare a separate data directory before running them. See [README_TOPAS_MULTIPHASE_GUI.md](README_TOPAS_MULTIPHASE_GUI.md) for the main workflow.

The optional example Origin scripts expect SampleA, SampleB and SampleC in ND/TOPAS under the working directory. Use each sample name as the stem of the INP, X_Yobs and Yobs_Ycalc_Diff files. The graph annotation reads Rwp from a matching OUT file when available. Without a value, only the sample name is shown.
