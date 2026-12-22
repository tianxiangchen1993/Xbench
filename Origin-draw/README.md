# Origin-draw

Start `RunOrigin.cmd` after installing XBench and its Origin support. The default local web interface uses the built files under `web/dist`. Run `RunOrigin.cmd legacy` to open the desktop interface. Web-only selection and report controls are described in [UserGuide.md](UserGuide.md).

The web server sends the reviewed file list, sample labels, plot settings and export options to an isolated worker. The worker reads the selected curves, creates worksheets and graph pages, builds multi-layer graphs, saves the OPJU and checks the reopened axes. The optional presentation embeds editable Origin graph objects. Keep the clipboard free during export.

To scan from a terminal, run `python origin_total_scattering.py ./data --scan-only`. To rebuild the web client, run `npm ci` followed by `npm run build` in the web directory. To run the Python tests, use `python -m pytest` in the Origin-draw directory.

Native export requires Windows, OriginPro and the matching Python integration. PowerPoint is needed for the interactive verification step. The scientific inputs, archived runs and machine-specific installer state are excluded from the source distribution.
