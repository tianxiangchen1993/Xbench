# Working with XBench

1. Start the launcher and select a workbench. If a separate tool is missing, check its path and install the dependencies shown on its card.
2. Choose **Add files** to inspect individual curves or **Add directory** to scan a collection. Check the file classification, units, sample names and warnings before comparing curves.
3. In the PDF workbench, inspect `.iq`, `.sq`, `.fq`, `.gr`, `.lorch.gr` and `.fgr` files. Choose **Overlay** for a common baseline or **Stack** for separated traces. Keep different physical quantities on separate axes.
4. Choose **Export report** for PNG, PowerPoint, Word or Offline HTML. Check the exported labels and axes. **No fitting** is performed by this preview. **Source files preserved** means the preview and report operations leave input files unchanged.
5. For editable total-scattering objects, open Origin-draw. Select files, confirm labels and column mappings, then edit plot ranges and export. Keep the source project and presentation together.
6. Use the XAS tool to review normalization and fits. Use the TOPAS tool for model-specific phase labels, reflection lists and refinement results. Confirm the active model, tolerances and fit ranges before reporting parameters.
7. For electrochemistry, review the method, cycle, potential reference and current units. The example uses synthetic signals. Put personal runs in a private working directory.

On Windows, wait for the launcher to finish installing dependencies on first use. Run the repair launcher if an interpreter was moved. Reopen the launcher after changing optional integrations.
