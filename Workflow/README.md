# Raw data to PowerPoint in one run

`RunWorkflow.cmd "C:\path\to\data"` reads a folder of raw files, cleans and analyses them, builds an Origin project, arranges combined graph pages, and writes a PowerPoint whose graphs open in Origin on a double-click.

## Set up on Windows, once

1. Install OriginPro 2021 or later and desktop PowerPoint. Start Origin once so that it is activated.
2. Install uv (`winget install --id=astral-sh.uv -e`), or install 64-bit Python 3.12 and run `py -3.12 -m venv "%LOCALAPPDATA%\XBench\venv"`.
3. Unzip the project to a short local path such as `C:\XBench`. Avoid OneDrive folders.
4. Run `InstallOriginSupport.cmd`. It builds the Python environment and adds the Origin packages.
5. Run `RunWorkflow.cmd --check`. Every line should say `ok`.
6. Run `RunWorkflow.cmd demo`, then double-click a graph in the PowerPoint it makes.
7. Run `RunWorkflow.cmd examples` for the same with real instrument files of the seven tests. They are in the zip package only; `Workflow\example_data\SOURCES.md` says where each comes from and its licence.

If several Origin versions are installed, `--check` shows which one is registered and will be used. To change it, start the version you want once as administrator. PowerPoint 2019 has a fault, reported by OriginLab, that pastes graphs as pictures; this workflow embeds them another way, but test the demo there first.

## Run it on your data

Drag the data folder onto `RunWorkflow.cmd`. Results go to a new folder beside the data, `<data>_<date>_XBench`. Raw files are never changed. Leave the clipboard alone until it finishes, because Origin hands over its graphs through it.

| Result | What it is |
| --- | --- |
| `cleaning_log.csv` | every file read, what was changed, what to check, and files not used with the reason |
| `cleaned\` | the numbers that are plotted |
| `metrics.csv` | peak positions and widths, Rw, edge energy and so on |
| `previews\` | quick pictures made without Origin |
| `<data>.opju` | workbooks, single graphs and combined pages |
| `<data>.pptx` | the report, with Origin objects |

`--no-origin` stops after the previews. `--project X.opju` makes only the PowerPoint from a saved project; use the same data and settings.

## Files it reads

The type of a file is decided from its first bytes and first 100 lines. The extension is only weak evidence.

| Test | Read | Recognised, with the export to use instead |
| --- | --- | --- |
| XRD | `.xrdml`, Bruker `.brml` and RAW (1.01, 4.00), `.uxd`, Rigaku `.ras` `.rasx` `.asc`, GSAS powder text, `.xy` `.xye` and text tables | STOE raw, older Bruker RAW |
| UV-vis | JCAMP, Avantes, Ocean Optics, CRAIC, Shimadzu and Cary text, Galactic `.spc`, text tables | Avantes binary files, Shimadzu UVProbe `.spc` |
| XPS | VAMAS, SPECS `.xy`, Scienta text, CasaXPS table export, text tables | SPECS `.sle` `.xml`, PHI, Igor, VAMAS maps |
| FTIR | JCAMP, Bruker OPUS, OMNIC `.spa`, Agilent `.asp`, Galactic `.spc`, text tables | OMNIC `.spg` `.srs`, interferogram-only files |
| Solid-state NMR | Bruker TopSpin processed 1D folders, TopSpin text export, JCAMP | raw data only, 2D spectra, JEOL `.jdf` |
| EPR | Bruker `.DTA`/`.DSC`, WinEPR `.spc`/`.par`, Magnettech `.xml`, text tables | 2D series |
| Raman | Renishaw `.wdf`, LabSpec and B&W Tek text, JCAMP, Galactic `.spc`, text tables | maps and series of more than 40 spectra |
| Total scattering, XAS, electrochemistry | `.iq` `.sq` `.fq` `.gr` `.lorch.gr` `.fgr`, Athena `.nor` `.nder` `.chik3` `.chir_mag` `.chir_re`, CHI text | |

Any other `.csv` `.txt` `.dat` with columns of numbers is drawn under "Other data" (first two columns). A four-column `.xye`, `.xy` or `.fgr` is drawn as observed, calculated and difference.

### When two types are possible

The stronger evidence wins, in this order:

1. a file signature or a unique first line;
2. several header keys of one instrument format;
3. column titles or units that name the measurement;
4. a specific extension such as `.xye` or `.gr`;
5. a folder or file name with the word `xrd`, `uvvis`, `uv-vis`, `xps`, `ftir`, `ir`, `nmr`, `ssnmr`, `epr`, `esr` or `raman`, for tables without column titles.

Gamry, potentiostat (EC-Lab, Ivium), thermal analysis and mass spectrometer exports are recognised and not drawn. If two types are equally likely, the file is not plotted and both are named. Instrument files that are recognised but cannot be read are listed with the export that works. `cleaning_log.csv` says for every file what it was recognised as and why. To decide yourself, add to the settings, with patterns on the path inside the data folder:

```json
"file_types": {"batch3/*.txt": "raman", "notes/*": "ignore"}
```

The values are `xrd`, `uvvis`, `xps`, `ftir`, `raman`, `nmr`, `epr`, `table` and `ignore`. Apart from `ignore` they apply only to plain tables of numbers. A table titled `theta` is taken as diffraction with a warning to check that the angles are 2θ.

## What cleaning does

Rows with NaN or infinite values are removed, data are sorted by x, and repeated x values are averaged. Voltammetry rows keep their order, EPR points are never averaged, and NMR spectra are not checked for spikes. Binding energy, wavenumber and ppm axes are drawn from high to low. Single-point spikes are reported but kept. Copy `settings.example.json`, change it and pass it with `--config` to crop, normalise, remove spikes or rename curves. No smoothing or background subtraction is done.

For UV-vis, FTIR and Raman the bands are listed (minima in transmittance); for XPS the energy of the maximum and a width estimate, without a fit; for NMR the peak positions; for EPR the fields of the maximum and minimum, the peak-to-peak width, the zero crossing, and g when the file states the microwave frequency (no width or g when several lines overlap). No charge correction is made for XPS.

Peak values are quick estimates from the curve, not profile fits. The |χ(R)| peak is not corrected for phase shift. Rw is unweighted and can differ from the value your refinement program prints.
