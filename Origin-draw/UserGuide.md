# Total scattering workflow

1. Select a dataset root and scan. Review sample labels, XYE columns and the horizontal axis. Select or remove complete samples, formats or individual files. Restore a selection if needed. This leaves the original files in place. Rescanning resets the selection and ranges.
2. Check the preview. Edit axis bounds and major intervals, apply settings to a group or reset defaults. Changing the XYE interpretation can reset ranges. Check both data and fitted files, which may appear in separate rows.
3. Save the Origin project and select the optional PowerPoint export. The worker uses the selected data for single graphs and multi-layer layouts. It reopens the saved project to compare the requested and saved limits. Review any discrepancy by graph and axis.
4. Graphs are copied through the clipboard. The previous clipboard contents may be replaced. If presentation export fails, retain the saved project. Double-click a graph in PowerPoint on a computer with an Origin OLE editor to inspect it.

## Layout

The cover follows the data folder name. XYE and I(Q) share a row. S(Q) and F(Q) are paired per sample. G(r) and Lorch curves use grids of up to four panels ordered by decreasing Qmax. The fit overview stacks multiple layers in one Origin object. Individual fit pages use matching parameter tables or structure images where available. Numbered models and segmented fits are grouped separately. Empty groups are omitted and large groups span pages.

## Checks and recovery

Run `CheckOrigin.cmd` to generate synthetic data, exercise the native workflow and inspect the resulting presentation with PowerPoint. This requires a Windows host with both applications. To retry an export with the original selection, keep the same data and run the following command.

```bat
run_ole.cmd --request "run\request.json" --project "output\report.opju"
```
