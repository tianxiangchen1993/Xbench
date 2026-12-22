# Third-Party Notices

## wtEXAFS

The WT-EXAFS calculation in `xafs_software/wavelet.py` is a portable adaptation
of the numerical workflow from wtEXAFS:

- Project: https://github.com/Himmelspol/wtEXAFS
- Version: 0.2.1
- Source revision: `d6a921c02bfef16910329cf0222545ce21a7ee60`
- Copyright: Copyright (C) 2022 Zhihang Ye
- License: GNU General Public License version 3 or later

The original Windows-only GUI and `pywin32` integration are not bundled. The
adapted implementation preserves the forward Morlet/Cauchy calculation and
legacy WT text layout while providing cross-platform file, GUI, and CLI APIs.

The complete GPL license text is included in the top-level `LICENSE` file.
