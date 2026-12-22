from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from . import fitting, style
from .lcf import LCF_METADATA_KEY
from .models import Metric, PipelineResult, SampleResult
from .readers import read_table
from .utils import normalize_name
from .xas_edges import XANES_METADATA_KEY


STRUCTURED_REPORT_PROFILE = "structured_xafs"


def write_report(
    results: list[SampleResult],
    output_root: str | Path,
    report_name: str,
    project_artifacts: list[Path] | None = None,
    report_config: dict[str, Any] | None = None,
) -> tuple[Path, Path, list[Path]]:
    out_root = Path(output_root)
    report_dir = out_root / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)

    report_path = report_dir / report_name
    manifest_path = report_dir / "artifact_manifest.csv"
    metadata_path = report_dir / "xafs_metadata.json"
    log_path = report_dir / "xafs_pipeline.log"
    project_artifacts = project_artifacts or []
    report_config = report_config or {}
    report_artifacts: list[Path] = []

    lines = ["# XAFS Analysis Report", ""]
    if not results:
        lines.extend(["No samples were discovered.", ""])
    if project_artifacts:
        lines.extend(["## Project Artifacts", ""])
        for artifact in project_artifacts:
            lines.append(f"- `{artifact}`")
        lines.append("")
    for result in results:
        lines.extend(_sample_section(result))
    report_path.write_text("\n".join(lines), encoding="utf-8")
    metadata_path.write_text(json.dumps(_metadata(results), indent=2), encoding="utf-8")
    log_path.write_text("\n".join(_log_lines(results)) + "\n", encoding="utf-8")
    report_artifacts.extend(_write_office_reports(results, report_path, report_config))

    with manifest_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["sample", "artifact_type", "path"])
        writer.writerow(["project", "json", metadata_path])
        writer.writerow(["project", "log", log_path])
        for artifact in report_artifacts:
            writer.writerow(["project", artifact.suffix.lstrip(".") or "file", artifact])
        for artifact in project_artifacts:
            writer.writerow(["project", artifact.suffix.lstrip(".") or "file", artifact])
        for result in results:
            for artifact in result.artifacts:
                writer.writerow([result.sample.name, artifact.suffix.lstrip(".") or "file", artifact])

    return report_path, manifest_path, report_artifacts


def build_pipeline_result(
    results: list[SampleResult],
    report_path: Path | None,
    manifest_path: Path | None,
    artifacts: list[Path] | None = None,
) -> PipelineResult:
    return PipelineResult(samples=results, report_path=report_path, manifest_path=manifest_path, artifacts=artifacts or [])


def _sample_section(result: SampleResult) -> list[str]:
    lines = [f"## {result.sample.name}", "", f"Source: `{result.sample.root}`", ""]
    if result.metrics:
        lines.extend(["### Metrics", ""])
        for metric in result.metrics:
            lines.append(f"- {metric.name}: {_format_metric(metric)}")
        lines.append("")
    if result.warnings:
        lines.extend(["### Warnings", ""])
        for warning in result.warnings:
            lines.append(f"- {warning}")
        lines.append("")
    xanes_entries = result.metadata.get(XANES_METADATA_KEY, [])
    if xanes_entries:
        lines.extend(["### XANES Windows", ""])
        for entry in xanes_entries:
            window = entry.get("xanes_window_ev") or entry.get("default_window_ev")
            lines.append(
                f"- {Path(entry['file']).name}: {entry['element']} {entry['edge']}, "
                f"E0={entry['e0']:.1f} eV, window={window[0]:.1f}-{window[1]:.1f} eV"
            )
        lines.append("")
    lcf_entries = result.metadata.get(LCF_METADATA_KEY, {}).get("summaries", [])
    if lcf_entries:
        lines.extend(["### LCF Summary", ""])
        for entry in lcf_entries:
            lines.append(_lcf_summary_line(entry))
        lines.append("")
    if result.artifacts:
        lines.extend(["### Artifacts", ""])
        for artifact in result.artifacts:
            lines.append(f"- `{artifact}`")
        lines.append("")
    return lines


def _write_office_reports(results: list[SampleResult], report_path: Path, report_config: dict[str, Any] | None = None) -> list[Path]:
    artifacts: list[Path] = []
    docx_path = report_path.with_suffix(".docx")
    pptx_path = report_path.with_suffix(".pptx")
    report_config = report_config or {}
    if report_config.get("profile") == STRUCTURED_REPORT_PROFILE:
        _write_structured_word_report(results, docx_path)
    else:
        _write_word_report(results, docx_path)
    artifacts.append(docx_path)
    _write_pptx_report(results, pptx_path)
    artifacts.append(pptx_path)
    return artifacts


def _write_word_report(results: list[SampleResult], path: Path) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt

    document = Document()
    section = document.sections[0]
    section.left_margin = Inches(0.8)
    section.right_margin = Inches(0.8)
    section.top_margin = Inches(0.75)
    section.bottom_margin = Inches(0.75)
    normal = document.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(10)

    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("XAFS Analysis Report")
    run.bold = True
    run.font.size = Pt(22)
    document.add_paragraph(f"Samples processed: {len(results)}")
    document.add_paragraph(f"Warnings: {sum(len(result.warnings) for result in results)}")

    if not results:
        document.add_heading("No Samples", level=1)
        document.add_paragraph("No samples were discovered.")

    for result in results:
        document.add_heading(result.sample.name, level=1)
        document.add_paragraph(f"Source: {result.sample.root}")
        if result.metrics:
            document.add_heading("Metrics", level=2)
            table = document.add_table(rows=1, cols=3)
            table.style = "Table Grid"
            header = table.rows[0].cells
            header[0].text = "Metric"
            header[1].text = "Value"
            header[2].text = "Unit"
            for metric in result.metrics:
                row = table.add_row().cells
                row[0].text = metric.name
                row[1].text = _metric_value(metric)
                row[2].text = metric.unit
        _add_xanes_window_paragraphs(document, result)
        _add_lcf_paragraphs(document, result)
        if result.warnings:
            document.add_heading("Warnings", level=2)
            for warning in result.warnings:
                document.add_paragraph(str(warning), style="List Bullet")
        figure_paths = _report_images(result)
        if figure_paths:
            document.add_heading("Figures", level=2)
            for figure_path in figure_paths[:8]:
                document.add_paragraph(figure_path.name)
                try:
                    document.add_picture(str(figure_path), width=Inches(6.3))
                except Exception:
                    document.add_paragraph(f"Image could not be embedded: {figure_path}")

    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)


def _write_structured_word_report(results: list[SampleResult], path: Path) -> None:
    from docx import Document
    from docx.shared import Inches, Mm

    document = Document()
    section = document.sections[0]
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.left_margin = Inches(0.5)
    section.right_margin = Inches(0.5)
    section.top_margin = Inches(0.5)
    section.bottom_margin = Inches(0.5)

    _configure_structured_styles(document)
    _add_structured_cover(document, results)

    table_number = 1
    figure_number = 1
    supplemental_number = 1
    for result in results:
        document.add_heading(result.sample.name, level=1)
        _add_structured_xanes_section(document, result, figure_number)
        if _structured_primary_xanes_image(result) is not None:
            figure_number += 1

        wt_written = _add_structured_wavelet_section(document, result, figure_number)
        figure_number += wt_written

        table_written, fit_written, supplemental_written = _add_structured_fit_section(
            document,
            result,
            table_number,
            figure_number,
            supplemental_number,
        )
        table_number += table_written
        figure_number += fit_written
        supplemental_number += supplemental_written

    _add_structured_methods_section(document)
    _add_structured_references_section(document)

    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)


def _configure_structured_styles(document: Any) -> None:
    from docx.shared import Pt

    _set_style_font(document.styles["Normal"], "Times New Roman", "SimSun", 12)
    heading_1 = document.styles["Heading 1"]
    _set_style_font(heading_1, "Arial", "SimHei", 15, bold=True)
    heading_1.paragraph_format.space_before = Pt(12)
    heading_1.paragraph_format.space_after = Pt(6)
    heading_2 = document.styles["Heading 2"]
    _set_style_font(heading_2, "Arial", "SimHei", 13, bold=True)
    heading_2.paragraph_format.space_before = Pt(10)
    heading_2.paragraph_format.space_after = Pt(4)

    for style_name in ("Caption", "List Bullet"):
        if style_name in document.styles:
            _set_style_font(document.styles[style_name], "Times New Roman", "SimSun", 10.5)


def _set_style_font(style: Any, ascii_font: str, east_asia_font: str, size: float, bold: bool | None = None) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    style.font.name = ascii_font
    style.font.size = Pt(size)
    if bold is not None:
        style.font.bold = bold
    rpr = style._element.get_or_add_rPr()
    rfonts = rpr.rFonts
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), ascii_font)
    rfonts.set(qn("w:hAnsi"), ascii_font)
    rfonts.set(qn("w:eastAsia"), east_asia_font)


def _set_run_font(run: Any, ascii_font: str = "Times New Roman", east_asia_font: str = "SimSun", size: float = 12) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    run.font.name = ascii_font
    run.font.size = Pt(size)
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.rFonts
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), ascii_font)
    rfonts.set(qn("w:hAnsi"), ascii_font)
    rfonts.set(qn("w:eastAsia"), east_asia_font)


def _add_structured_cover(document: Any, results: list[SampleResult]) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("X-ray absorption fine structure (XAFS) analysis")
    run.bold = True
    _set_run_font(run, "Arial", "SimHei", 22)

    document.add_paragraph("Analysis software: Athena and Artemis")
    document.add_paragraph("Analysis results: ")
    overview = ", ".join(result.sample.name for result in results) if results else "No samples found"
    document.add_paragraph(f"Sample overview: {overview}")
    document.add_paragraph("")


def _sample_k_weight(result: SampleResult) -> int:
    """k weight of the sample's chi(k) export (k2 in-situ, k3 ex-situ)."""
    return style.k_weight(None, result.sample.first("k_space"))


def _fit_image_k_weight(result: SampleResult, image: Path) -> int:
    """k weight a fit figure was plotted at, from its -k2/-k3 label."""
    _base, marker = style.strip_k_weight_marker(
        image.stem.split("_EXAFS_fit")[0]
    )
    if marker is not None:
        return marker
    weights = {dataset.weight for dataset in fitting.group_fit_datasets(result.sample.files)}
    return weights.pop() if len(weights) == 1 else style.DEFAULT_K_WEIGHT


def _add_structured_xanes_section(document: Any, result: SampleResult, figure_number: int) -> None:
    document.add_heading("1. XANES processing", level=2)
    document.add_paragraph("EKR space plot provides Origin format and raw data, as shown below: ")
    image = _structured_primary_xanes_image(result)
    if image is not None:
        _add_structured_image(document, image, width_inches=7.0)
        caption = (
            f"Figure {figure_number}. (left) Normalised X-ray absorption near-edge spectra of "
            "sample and reference material, and the corresponding Extended X-ray Absorption Fine "
            f"Structure (EXAFS) shown in k{_sample_k_weight(result)} weighted k-space and R-space."
        )
        document.add_paragraph(caption, style="Caption")
    _add_structured_xanes_window_summary(document, result)
    _add_structured_analysis_placeholder(document)


def _add_structured_wavelet_section(document: Any, result: SampleResult, figure_number: int) -> int:
    document.add_heading("2. Wavelet transform", level=2)
    images = _structured_wavelet_images(result)
    written = 0
    for image in images:
        _add_structured_image(document, image, width_inches=7.0)
        document.add_paragraph(
            f"Figure {figure_number + written}. Wavelet transform of k{_sample_k_weight(result)} weighted EXAFS signal of "
            "reference materials and samples using Morlet wavelet with kappa = 10, sigma = 1.",
            style="Caption",
        )
        written += 1
    _add_structured_analysis_placeholder(document)
    return written


def _add_structured_fit_section(
    document: Any,
    result: SampleResult,
    table_number: int,
    figure_number: int,
    supplemental_number: int,
) -> tuple[int, int, int]:
    document.add_heading("3. EXAFS fitting", level=2)
    table_written = 0
    fit_table = result.sample.first("fit_table")
    if fit_table is not None:
        document.add_paragraph(f"Table {table_number}. EXAFS fitting parameters at the {_structured_edge_label(result)} for reference materials and samples.", style="Caption")
        _add_structured_fit_table(document, fit_table)
        document.add_paragraph(
            "CN, coordination number; R, the distance to the neighboring atom; sigma2, the Mean "
            "Square Relative Displacement (MSRD); Delta E0, inner potential correction; R factor "
            "indicates the goodness of the fit.",
        )
        table_written = 1

    document.add_paragraph("Fit plot and K-Fit plot provides Origin format and raw data: ")
    fit_images = _structured_fit_images(result)
    regular_written = 0
    supplemental_written = 0
    for index, image in enumerate(fit_images):
        _add_structured_image(document, image, width_inches=6.6)
        label = _structured_fit_image_label(image)
        if index == 0:
            caption_prefix = f"Figure {figure_number}."
            regular_written = 1
        else:
            caption_prefix = f"Figure S{supplemental_number + supplemental_written}."
            supplemental_written += 1
        document.add_paragraph(
            f"{caption_prefix} The {_structured_edge_label(result)} EXAFS data and fitting curve of "
            f"{label} are shown in k{_fit_image_k_weight(result, image)} weighted {_structured_fit_space_label(image)}.",
            style="Caption",
        )
    _add_structured_analysis_placeholder(document)
    return table_written, regular_written, supplemental_written


def _add_structured_methods_section(document: Any) -> None:
    document.add_heading("4. Methods for review", level=1)
    document.add_paragraph(
        "Data reduction, data analysis, and EXAFS fitting were performed and analyzed with the "
        "Athena and Artemis programs of the Demeter data analysis packages. Theoretical scattering "
        "paths were calculated with FEFF and used to fit the EXAFS data in k-space and R-space."
    )


def _add_structured_references_section(document: Any) -> None:
    document.add_heading("5. Suggested XAS references", level=1)
    document.add_paragraph(
        "[1] B. Ravel and M. Newville, ATHENA, ARTEMIS, HEPHAESTUS: data analysis for X-ray "
        "absorption spectroscopy using IFEFFIT, Journal of Synchrotron Radiation 12, 537-541 (2005)."
    )
    document.add_paragraph(
        "[2] S. I. Zabinsky, J. J. Rehr, A. Ankudinov, R. C. Albers, and M. J. Eller, Multiple-scattering "
        "calculations of X-ray-absorption spectra, Physical Review B 52, 2995-3009 (1995)."
    )


def _add_structured_xanes_window_summary(document: Any, result: SampleResult) -> None:
    entries = result.metadata.get(XANES_METADATA_KEY, [])
    if not entries:
        return
    for entry in entries:
        window = entry.get("xanes_window_ev") or entry.get("default_window_ev")
        document.add_paragraph(
            f"{Path(entry['file']).name}: {entry['element']} {entry['edge']}, "
            f"E0={entry['e0']:.1f} eV, XANES window={window[0]:.1f}-{window[1]:.1f} eV.",
        )


def _add_structured_analysis_placeholder(document: Any) -> None:
    document.add_paragraph("Summary: ")
    document.add_paragraph(" (Describe the coordination environment, peak shifts, scattering paths or fit quality.)")


def _add_structured_image(document: Any, image: Path, width_inches: float) -> None:
    from docx.shared import Inches

    try:
        document.add_picture(str(image), width=Inches(width_inches))
    except Exception:
        document.add_paragraph(f"Image could not be embedded: {image}")


def _add_structured_fit_table(document: Any, path: Path) -> None:
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT

    frame = read_table(path)
    headers = ["Sample", "Path", "CN", "R/Å", "σ²", "ΔE0", "S0²", "R factor"]
    source_columns = [_structured_fit_table_column(frame, header) for header in headers]
    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for cell, header in zip(table.rows[0].cells, headers):
        cell.text = header
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    for _index, row_values in frame.iterrows():
        cells = table.add_row().cells
        for cell, source_column in zip(cells, source_columns):
            cell.text = "" if source_column is None else str(row_values.get(source_column, ""))
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def _structured_fit_table_column(frame: Any, header: str) -> str | None:
    aliases = {
        "Sample": ("sample", "no", "no.", "name"),
        "Path": ("path",),
        "CN": ("cn", "c.n.", "c.n.(n)", "n"),
        "R/Å": ("r", "r/a", "r/angstrom", "r(å)", "r/å"),
        "σ²": ("sigma2", "sigma^2", "σ2", "σ²"),
        "ΔE0": ("de0", "deltae0", "delta e0", "ΔE0"),
        "S0²": ("s02", "s0^2", "s0²"),
        "R factor": ("r factor", "rfactor", "r-factor"),
    }
    wanted = {_structured_column_key(alias) for alias in aliases[header]}
    for column in frame.columns:
        if _structured_column_key(str(column)) in wanted:
            return str(column)
    return None


def _structured_column_key(value: str) -> str:
    return (
        normalize_name(value)
        .replace("å", "a")
        .replace("angstrom", "a")
        .replace("σ", "sigma")
        .replace("²", "2")
        .replace("^", "")
        .replace("δ", "delta")
        .replace("Δ".lower(), "delta")
    )


def _structured_primary_xanes_image(result: SampleResult) -> Path | None:
    return _first_existing_image(result, ("combined_EKR", "overview", "XANES"))


def _structured_wavelet_images(result: SampleResult) -> list[Path]:
    images = _matching_images(result, ("WT_ALL_nature_style", "WT_ALL_independent_scale"))
    if images:
        return images[:2]
    return _matching_images(result, ("_WT_",))[:2]


def _structured_fit_images(result: SampleResult) -> list[Path]:
    return sorted(
        _matching_images(result, ("EXAFS_fit",)),
        key=lambda path: (path.stem.lower().replace("rspace", "z_rspace"), path.name.lower()),
    )


def _matching_images(result: SampleResult, needles: tuple[str, ...]) -> list[Path]:
    matches = []
    for artifact in _report_images(result):
        name = artifact.name
        if any(needle in name for needle in needles):
            matches.append(artifact)
    return matches


def _first_existing_image(result: SampleResult, needles: tuple[str, ...]) -> Path | None:
    matches = _matching_images(result, needles)
    return matches[0] if matches else None


def _structured_edge_label(result: SampleResult) -> str:
    entries = result.metadata.get(XANES_METADATA_KEY, [])
    if entries:
        entry = entries[0]
        return f"{entry['element']} {entry['edge']}-edge"
    return f"{result.sample.name} edge"


def _structured_fit_image_label(path: Path) -> str:
    stem = path.stem
    for suffix in ("_EXAFS_fit_kspace_K0to12", "_EXAFS_fit_Rspace_R0to4"):
        stem = stem.replace(suffix, "")
    return stem.replace("_", " ")


def _structured_fit_space_label(path: Path) -> str:
    lowered = path.stem.lower()
    if "rspace" in lowered:
        return "R-space"
    if "kspace" in lowered:
        return "k-space"
    return "EXAFS space"


def _add_xanes_window_paragraphs(document: Any, result: SampleResult) -> None:
    entries = result.metadata.get(XANES_METADATA_KEY, [])
    if not entries:
        return
    document.add_heading("XANES Windows", level=2)
    for entry in entries:
        window = entry.get("xanes_window_ev") or entry.get("default_window_ev")
        document.add_paragraph(
            f"{Path(entry['file']).name}: {entry['element']} {entry['edge']}, "
            f"E0={entry['e0']:.1f} eV, window={window[0]:.1f}-{window[1]:.1f} eV",
            style="List Bullet",
        )


def _add_lcf_paragraphs(document: Any, result: SampleResult) -> None:
    entries = result.metadata.get(LCF_METADATA_KEY, {}).get("summaries", [])
    if not entries:
        return
    document.add_heading("LCF Summary", level=2)
    for entry in entries:
        document.add_paragraph(_lcf_summary_line(entry).lstrip("- "), style="List Bullet")


def _write_pptx_report(results: list[SampleResult], path: Path) -> None:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    # Final-deliverable structure (Example-XAS.pptx): title, then per
    # sample group an EKR slide, a WT grid slide, the EXAFS fit table, and
    # one k|R fit-pair slide per fitted dataset.
    _ppt_title_slide(prs, _ppt_title(results), f"{len(results)} sample group(s)")
    for result in results:
        images = _report_images(result)
        ekr = next((p for p in images if p.name.endswith("_combined_EKR.png")), None)
        if ekr is not None:
            _ppt_figure_slide(prs, f"{result.sample.name} EKR", ekr)
        wt = next((p for p in images if "_WT_ALL_" in p.name), None)
        if wt is not None:
            _ppt_figure_slide(prs, f"{result.sample.name} WT", wt)
        _ppt_fit_table_slide(prs, result)
        pairs: dict[str, dict[str, Path]] = {}
        for image in images:
            if "_EXAFS_fit_kspace_" in image.name:
                pairs.setdefault(image.name.split("_EXAFS_fit_")[0], {})["k"] = image
            elif "_EXAFS_fit_Rspace_" in image.name:
                pairs.setdefault(image.name.split("_EXAFS_fit_")[0], {})["r"] = image
        for label in sorted(pairs):
            _ppt_fit_pair_slide(prs, result.sample.name, label, pairs[label])
    path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(path)


def _ppt_title(results: list[SampleResult]) -> str:
    for result in results:
        edge = result.metadata.get("xas_edge") or {}
        element = edge.get("element") if isinstance(edge, dict) else None
        edge_name = edge.get("edge") if isinstance(edge, dict) else None
        if element and edge_name:
            return f"{element} {edge_name} XAFS analysis"
    return "XAFS analysis"


def _ppt_fit_pair_slide(prs: Any, sample_name: str, label: str, pair: dict[str, Path]) -> None:
    from pptx.util import Inches

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    _ppt_heading(slide, f"{sample_name} {label}")
    for index, key in enumerate(("k", "r")):
        image = pair.get(key)
        if image is None:
            continue
        slide.shapes.add_picture(
            str(image), Inches(0.4 + index * 6.5), Inches(1.2), width=Inches(6.3), height=Inches(5.6)
        )


def _ppt_fit_table_slide(prs: Any, result: SampleResult) -> None:
    from pptx.util import Inches, Pt

    tables = result.sample.files.get("fit_table", [])
    if not tables:
        return
    rows = _read_fit_table_rows(tables[0])
    if len(rows) < 2:
        return
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    _ppt_heading(slide, f"{result.sample.name} EXAFS fitting")
    shape = slide.shapes.add_table(
        len(rows), len(rows[0]), Inches(0.2), Inches(1.1), Inches(12.9), Inches(0.45 * len(rows))
    )
    for row_index, row in enumerate(rows):
        for col_index, value in enumerate(row):
            cell = shape.table.cell(row_index, col_index)
            cell.text = value
            for paragraph in cell.text_frame.paragraphs:
                paragraph.font.size = Pt(13 if row_index == 0 else 12)
                paragraph.font.bold = row_index == 0
    note = slide.shapes.add_textbox(Inches(0.2), Inches(6.6), Inches(12.9), Inches(0.7))
    note.text_frame.word_wrap = True
    note.text_frame.text = (
        "aCN, coordination number; bR, distance to the neighbouring atom; "
        "cσ2, mean square relative displacement; dΔE0, inner potential correction; "
        "R-factor indicates the goodness of the fit."
    )
    note.text_frame.paragraphs[0].font.size = Pt(11)


def _read_fit_table_rows(path: Path) -> list[list[str]]:
    import csv

    try:
        text = Path(path).read_text(encoding="utf-8-sig", errors="ignore")
    except OSError:
        return []
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return []
    delimiter = "\t" if "\t" in lines[0] else ","
    rows = [row for row in csv.reader(lines, delimiter=delimiter) if any(cell.strip() for cell in row)]
    if not rows:
        return []
    width = max(len(row) for row in rows)
    return [[cell.strip() for cell in row] + [""] * (width - len(row)) for row in rows]


def _ppt_title_slide(prs: Any, title: str, subtitle: str) -> None:
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    title_box = slide.shapes.add_textbox(Inches(0.7), Inches(2.2), Inches(12.0), Inches(0.8))
    paragraph = title_box.text_frame.paragraphs[0]
    paragraph.alignment = PP_ALIGN.CENTER
    run = paragraph.add_run()
    run.text = title
    run.font.size = Pt(34)
    run.font.bold = True
    run.font.color.rgb = RGBColor(25, 37, 62)
    sub_box = slide.shapes.add_textbox(Inches(0.7), Inches(3.1), Inches(12.0), Inches(0.4))
    sub = sub_box.text_frame.paragraphs[0]
    sub.alignment = PP_ALIGN.CENTER
    run = sub.add_run()
    run.text = subtitle
    run.font.size = Pt(16)
    run.font.color.rgb = RGBColor(67, 70, 85)


def _ppt_summary_slide(prs: Any, results: list[SampleResult]) -> None:
    from pptx.util import Inches, Pt

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    _ppt_heading(slide, "Run Summary")
    items = [
        f"Samples: {len(results)}",
        f"Warnings: {sum(len(result.warnings) for result in results)}",
        f"Figures: {sum(len(_report_images(result)) for result in results)}",
    ]
    box = slide.shapes.add_textbox(Inches(0.9), Inches(1.5), Inches(11.5), Inches(4.8))
    frame = box.text_frame
    frame.clear()
    for index, item in enumerate(items):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text = item
        paragraph.level = 0
        paragraph.font.size = Pt(20)


def _ppt_sample_slide(prs: Any, result: SampleResult) -> None:
    from pptx.util import Inches, Pt

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    _ppt_heading(slide, result.sample.name)
    box = slide.shapes.add_textbox(Inches(0.7), Inches(1.25), Inches(12.0), Inches(5.7))
    frame = box.text_frame
    frame.word_wrap = True
    lines = [f"Source: {result.sample.root}"]
    for metric in result.metrics[:8]:
        lines.append(f"{metric.name}: {_format_metric(metric)}")
    for warning in result.warnings[:4]:
        lines.append(f"Warning: {warning}")
    for index, line in enumerate(lines):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text = line
        paragraph.font.size = Pt(13)


def _ppt_figure_slide(prs: Any, sample_name: str, figure_path: Path) -> None:
    from pptx.util import Inches

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    _ppt_heading(slide, f"{sample_name}: {figure_path.stem}")
    try:
        slide.shapes.add_picture(str(figure_path), Inches(0.8), Inches(1.1), width=Inches(11.7), height=Inches(5.8))
    except Exception:
        box = slide.shapes.add_textbox(Inches(0.8), Inches(2.8), Inches(11.7), Inches(0.6))
        box.text_frame.text = f"Could not embed image: {figure_path}"


def _ppt_heading(slide: Any, text: str) -> None:
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt

    box = slide.shapes.add_textbox(Inches(0.6), Inches(0.35), Inches(12.1), Inches(0.55))
    paragraph = box.text_frame.paragraphs[0]
    run = paragraph.add_run()
    run.text = text
    run.font.size = Pt(22)
    run.font.bold = True
    run.font.color.rgb = RGBColor(25, 37, 62)


def _report_images(result: SampleResult) -> list[Path]:
    return [path for path in result.artifacts if path.suffix.lower() == ".png" and path.exists()]


def _metric_value(metric: Metric) -> str:
    return f"{metric.value:.6g}" if isinstance(metric.value, float) else str(metric.value)


def _format_metric(metric: Metric) -> str:
    if isinstance(metric.value, float):
        value = f"{metric.value:.6g}"
    else:
        value = str(metric.value)
    return f"{value} {metric.unit}".strip()


def _metadata(results: list[SampleResult]) -> dict[str, object]:
    return {
        "samples": [
            {
                "name": result.sample.name,
                "root": str(result.sample.root),
                "metadata": result.metadata,
                "warnings": result.warnings,
            }
            for result in results
        ]
    }


def _log_lines(results: list[SampleResult]) -> list[str]:
    lines = ["XAFS pipeline log"]
    for result in results:
        for entry in result.metadata.get(XANES_METADATA_KEY, []):
            window = entry.get("xanes_window_ev") or entry.get("default_window_ev")
            lines.append(
                f"XANES {result.sample.name} {entry.get('role', '')} {Path(entry['file']).name}: "
                f"element={entry['element']} edge={entry['edge']} e0={entry['e0']:.1f} "
                f"window={window[0]:.1f}-{window[1]:.1f} eV source={entry.get('source', 'unknown')}"
            )
        for entry in result.metadata.get(LCF_METADATA_KEY, {}).get("summaries", []):
            parts = [f"LCF {result.sample.name} {entry.get('source_file', '')}"]
            if _is_number(entry.get("rfactor")):
                parts.append(f"rfactor={float(entry['rfactor']):.6g}")
            if _is_number(entry.get("Rh0_fraction_percent")) and _is_number(entry.get("Rh3_fraction_percent")):
                parts.append(
                    f"Rh0={float(entry['Rh0_fraction_percent']):.3g}% "
                    f"Rh3={float(entry['Rh3_fraction_percent']):.3g}%"
                )
            lines.append(" ".join(parts))
        for warning in result.warnings:
            lines.append(f"WARNING {result.sample.name}: {warning}")
    return lines


def _lcf_summary_line(entry: dict[str, Any]) -> str:
    parts = [f"- {entry.get('source_file', 'LCF file')}"]
    if _is_number(entry.get("rfactor")):
        parts.append(f"R-factor={float(entry['rfactor']):.6g}")
    if _is_number(entry.get("Rh0_fraction_percent")):
        parts.append(f"Rh0={float(entry['Rh0_fraction_percent']):.2f}%")
    if _is_number(entry.get("Rh3_fraction_percent")):
        parts.append(f"Rh3+={float(entry['Rh3_fraction_percent']):.2f}%")
    if _is_number(entry.get("average_Rh_valence")):
        parts.append(f"avg Rh valence={float(entry['average_Rh_valence']):.3f}")
    return ", ".join(parts)


def _is_number(value: Any) -> bool:
    try:
        return value is not None and str(value).lower() != "nan" and float(value) == float(value)
    except (TypeError, ValueError):
        return False
