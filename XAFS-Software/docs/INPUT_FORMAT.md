# Input Format

Set `project.data_root` in `config.yaml`, then place real sample folders under
that directory.

Recognized file roles:

| Role | Common names |
| --- | --- |
| XANES | `*.nor` |
| Derivative | `*.nder` |
| k-space | `*.chik3`, `*.chik2`, `*.k3`, `*.k2` |
| R magnitude | `*.chir_mag`, `*.rmag`, `*-k2.rmag` |
| R real | `*.chir_re`, `*.rre`, `*-k2.rre` |
| Wavelet | `wt_marked_MULTIPLE.txt` |
| Fit table | `*fitting*.csv`, `*fit*.csv` |
| LCF spectrum | `*.lcf` |
| LCF sequence | `*lcf_sequence*.xls*`, `*LCF*sequence*.xls*`, `*LCF*Sequence*.xls*` |
| Artemis project | `*.fpj`, `*.prj` |

The reader expects at least two numeric columns for plotted curves.
For Athena LCF files, the parser reads component weights from header rows such
as `# . Rh_foil ...`, reads the `energy data fit ...` table, normalizes
component fractions to sum to 1, and reports Rh0/Rh3+ fractions when both
Rh_foil and Rh2O3 are present. Set `lcf.label_mode: swapped` in `config.yaml`
only for datasets where Athena component labels were confirmed to be reversed.

## k2 and k3 weights

k2-weighted and k3-weighted data are both supported, including both weights
of the same sample side by side. The weight is read from the
`Artemis.output_kweight` header when present, else from the file name
(`.chik2` / `.k2` / `-k2.rmag` versus `.chik3` / `.k3` / unmarked `.rmag`).
Fit figures are then written per weight (`Sample0-1-k2_EXAFS_fit_kspace...`,
`Sample0-1-k3_EXAFS_fit_kspace...`) with matching axes: the k-space x axis is
k (A^-1) at either weight, the y axis is k^2 chi(k) (A^-2) or k^3 chi(k)
(A^-3), and R-space magnitude units are A^-3 for a k2 transform and A^-4
for k3. An unmarked `marked.chir_mag` takes the weight of its companion
`marked.chik2` / `marked.chik3` export.
