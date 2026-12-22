# XBench

XBench scans scientific files, groups curves by sample and technique, and provides a workbench for reviewing plots and exporting reports. The core can be used without a desktop interface. XAS, XRD, PDF and electrochemistry have separate readers and processing rules.

| Task | Entry point | Working data |
| --- | --- | --- |
| Inspect a collection | `RunXBench.cmd` or `xbench` | Individual files and sample directories |
| Compare absorption spectra and fits | `XAFS-Software/run_xafs_plotter.bat` | Athena and Artemis exports |
| Inspect multiphase refinements | `TOPAS_data-processing-plot/run_topas_multiphase_gui.bat` | TOPAS models, profiles and reflections |
| Review total scattering and export Origin graphs | `RunOrigin.cmd` | XYE, I(Q), S(Q), F(Q), G(r), Lorch and fit curves |
| Review electrochemistry | `ElectrochemWeb/run.py` | CHI760E TXT and companion BIN files in a ZIP |
| Extend file recognition | `src/xbench_core` | Reader and technique registries, including echem and EPR plugins |

## Start on Windows

Run `RunXBench.cmd` with uv available. The launcher creates a per-machine environment under `%LOCALAPPDATA%\XBench\venv`. Use `InstallOriginSupport.cmd` on the computer where OriginPro is installed. Use `RepairEnvironment.cmd` if the managed interpreter cannot start. Individual tools can be located inside the repository or next to the XBench directory.

## Install from source

Use Python 3.12 for the full Windows workflow. In a virtual environment, run the following commands from the directory containing pyproject.toml.

```sh
python -m pip install -e ".[gui,plot,report,dev]"
xbench-core ./data --inspect
xbench
```

Install the optional legacy dependencies for independent XAS and TOPAS tools. The local electrochemistry server has its own requirements file. The Origin integration requires an installed and licensed Windows application. The web interface for Origin-draw includes a built frontend.

## Data handling

Keep private inputs, output reports and instrument logs outside the software tree. Review file names, sample labels, document properties and embedded objects before distributing a report. Software does not anonymize user-provided data automatically. Reference measurements and processing parameters belong to the current analysis.

See [UserGuide.md](UserGuide.md) for a walkthrough and [DESIGN.md](DESIGN.md) for the plugin contract. Run `python scripts/ci_check.py` from this directory to check the application. The standalone tools have separate test suites.
