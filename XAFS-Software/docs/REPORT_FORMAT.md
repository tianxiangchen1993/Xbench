# XAFS Report Format Profiles

The default report profile preserves the original lightweight English summary.
Use the optional `structured_xafs` profile for a structured Word report.

```yaml
report:
  name: xafs_report.md
  profile: structured_xafs
  language: en
  structure_reference: pptx
  template_style: xafs_delivery
```

## `structured_xafs`

This profile uses English headings, figure captions and analysis prompts.

The PPTX reference is treated as a structure guide only. The generated Word
report embeds pipeline artifacts instead of extracting EMF images from the PPTX.

## Section Map

1. Cover block: report title, analysis software, and sample overview.
2. Sample section: one top-level heading per discovered sample or element.
3. `1. XANES processing`: combined EKR/XANES/k-space/R-space figure plus XANES edge
   metadata.
4. `2. Wavelet transform`: wavelet transform comparison figures.
5. `3. EXAFS fitting`: fitting-parameter table followed by k-space and R-space fit
   figures.
6. `4. Methods for review`: Athena/Artemis/FEFF method text.
7. `5. Suggested XAS references`: recommended XAS references.

## Figure And Table Rules

- XANES/EKR figures prefer `*_combined_EKR.png`, then `*_overview.png`, then
  XANES-specific figures.
- Wavelet sections prefer `*_WT_ALL_nature_style.png` and
  `*_WT_ALL_independent_scale.png`; if these are missing, the first available
  WT figures are used.
- Fit figures use `*_EXAFS_fit_kspace_K0to12.png` and
  `*_EXAFS_fit_Rspace_R0to4.png`.
- Fitting tables are normalized to:
  `Sample`, `Path`, `CN`, `R/Å`, `σ²`, `ΔE0`, `S0²`, `R factor`.

## Compatibility

When `report.profile` is omitted or set to `default`, the report generator keeps
the existing Markdown, DOCX, PPTX, manifest, and log behavior.
