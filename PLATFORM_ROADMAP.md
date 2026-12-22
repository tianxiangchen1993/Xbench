# XBench development roadmap

## Current components

The application combines a PySide6 shell, readers, plotting, report writers, optional native Origin support, a workflow runner and technique plugins. The independent tools also have their own entry points. See DESIGN.md for the dependency boundaries.

## Priorities

1. Extend shared file review and exclusion controls across techniques while preserving the original inputs and matching measured and fitted curves.
2. Carry plot ranges, tick intervals and group settings through previews and each supported exporter. Compare them with reopened graph layers.
3. Expand test coverage for uncertain quantities, unit conversion, duplicate samples and incomplete exports. Generate synthetic data for routine tests.
4. Preserve plugin registration and keep GUI, hardware and optional storage imports outside the base readers. Provide transaction-level diagnostics where a native exporter can fail independently.
5. Evaluate correlated measurements only when the sample identity, calibration, measurement time and experimental conditions support a comparison.

These are development priorities. Use the individual tool guides for available commands and verified file formats.
