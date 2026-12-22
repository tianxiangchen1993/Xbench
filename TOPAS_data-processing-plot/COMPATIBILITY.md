# TOPAS compatibility

Use Python 3.10 or later. Set TOPAS_GUI_PYTHON to choose the interpreter explicitly. Native export needs OriginPro and a compatible originpro package. The analysis and test modules that do not require COM can run independently.

The template search accepts ORIGIN_USER_FILES and falls back to the current account's document directory and built-in templates. Check graph type, worksheet column roles, layer order, profile axes and reflection markers. Inspect the output diagnostics and reopen the saved project. The spreadsheet renderer accepts TOPAS_ARTIFACT_TOOL for a locally installed module and uses an available Node runtime.

Regression tests use generated examples where possible. The optional external integration suite reads tests/fixtures/rietveld. Supply matching private fixtures locally to run those tests. Do not commit experimental files.
