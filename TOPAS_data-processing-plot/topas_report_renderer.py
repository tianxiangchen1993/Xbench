from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from topas_multiphase_core import (
    build_reflection_table,
    load_profile,
    make_rietveld_figure,
    parse_inp_phases,
)
from topas_report_model import MethodReport, ReportDocument, ReportPhase


PAGE = landscape(A4)
BLUE = colors.HexColor("#D9E2F3")


def _fmt(value: float | None, digits: int = 4) -> str:
    return "" if value is None else f"{value:.{digits}f}"


def _fmt_esd(value: float | None, esd: float | None) -> str:
    if value is None:
        return "N/A"
    if esd is None:
        return _fmt(value, 6).rstrip("0").rstrip(".")
    return f"{value:.6g} +/- {esd:.3g}"


def _phase_label(phase: ReportPhase) -> str:
    return phase.name or phase.phase_id


def _phase_report_label(phase: ReportPhase) -> str:
    label = _phase_label(phase)
    if label.casefold() in {"nmc", "ncm", "ncm111"} or "ni0.33co0.33mn0.33" in label.casefold():
        label = "NMC"
    return f"{label} ({phase.space_group})" if phase.space_group else label


def _styles():
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="ReportTitle", parent=styles["Title"], alignment=TA_CENTER, fontSize=18, leading=22, spaceAfter=4))
    styles.add(ParagraphStyle(name="ReportSubtitle", parent=styles["Heading2"], alignment=TA_CENTER, fontSize=12, leading=15, spaceAfter=8))
    styles.add(ParagraphStyle(name="Small", parent=styles["BodyText"], fontSize=7, leading=9))
    styles.add(ParagraphStyle(name="Tiny", parent=styles["BodyText"], fontSize=6, leading=7))
    return styles


def _table(data, widths=None, header=True, small=False):
    table = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    commands = [
        ("GRID", (0, 0), (-1, -1), 0.35, colors.black),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if header:
        commands.extend([("BACKGROUND", (0, 0), (-1, 0), BLUE), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")])
    if small:
        commands.append(("FONTSIZE", (0, 0), (-1, -1), 7))
    table.setStyle(TableStyle(commands))
    return table


def _method_map(document: ReportDocument) -> dict[tuple[str, str], MethodReport]:
    return {(item.sample, item.method): item for item in document.methods}


def _plot_for_method(method: MethodReport, asset_dir: Path) -> Path | None:
    if not method.profile_xy_path.exists() or not method.profile_fit_path.exists():
        return None
    profile = load_profile(method.profile_xy_path, method.profile_fit_path)
    phases = parse_inp_phases(method.inp_path)
    hkl_files = {
        phase.name: phase.hkl_path
        for phase in method.phases
        if phase.hkl_path is not None and phase.hkl_path.exists()
    }
    reflections = build_reflection_table(phases, hkl_files, profile, method.axis_kind)
    figure = make_rietveld_figure(
        profile,
        reflections,
        axis_kind=method.axis_kind,
        sample_name=method.sample,
    )
    path = asset_dir / f"{method.sample}_{method.method}_profile.png"
    figure.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(figure)
    return path


def _summary_table(document: ReportDocument, styles):
    phase_ids = list(dict.fromkeys(phase.phase_id for method in document.methods for phase in method.phases))
    labels = {
        phase.phase_id: _phase_report_label(phase)
        for method in document.methods
        for phase in method.phases
    }
    header = ["Sample", "Source"] + [labels.get(item, item) + " (%)" for item in phase_ids] + ["Rwp (%)", "Phase model", "Status"]
    rows = [header]
    for method in sorted(document.methods, key=lambda item: (item.sample, item.method)):
        by_id = {phase.phase_id: phase for phase in method.phases}
        rows.append(
            [
                method.sample,
                method.method,
                *[_fmt_esd(by_id[item].weight_percent, by_id[item].weight_esd) if item in by_id else "N/A" for item in phase_ids],
                _fmt(method.out.r_wp.value if method.out else None, 2),
                f"{len(method.phases)} phases",
                method.fraction_status,
            ]
        )
    return _table(rows, small=True)


def _diagnostic_table(document: ReportDocument):
    rows = [["Severity", "Code", "Message", "Sample", "Method", "Phase", "Source"]]
    for item in document.diagnostics:
        rows.append([
            item.severity,
            item.code,
            item.message,
            item.sample,
            item.method,
            item.phase,
            Path(item.source).name if item.source else "",
        ])
    return _table(rows, widths=[18 * mm, 30 * mm, 76 * mm, 18 * mm, 18 * mm, 38 * mm, 66 * mm], small=True)


def _sample_story(document: ReportDocument, sample: str, asset_dir: Path, styles):
    methods = [item for item in document.methods if item.sample == sample]
    story = [PageBreak(), Paragraph(f"Rietveld refinement - {sample}", styles["ReportSubtitle"])]
    metadata = [["Method", "Software", "Phase number", "Axis"]]
    for method in sorted(methods, key=lambda item: item.method):
        metadata.append([method.method, "TOPAS Academic V7", str(len(method.phases)), method.axis_kind])
    story.append(_table(metadata, small=True))
    story.append(Spacer(1, 5 * mm))

    ratio_header = ["Method"] + [_phase_report_label(phase) for phase in methods[0].phases] + ["Rwp (%)", "Fraction status"]
    ratio_rows = [ratio_header]
    for method in sorted(methods, key=lambda item: item.method):
        ratio_rows.append(
            [method.method]
            + [_fmt_esd(phase.weight_percent, phase.weight_esd) for phase in method.phases]
            + [_fmt(method.out.r_wp.value if method.out else None, 2), method.fraction_status]
        )
    story.append(_table(ratio_rows, small=True))
    story.append(Spacer(1, 5 * mm))

    plot_cells = []
    for method in sorted(methods, key=lambda item: item.method):
        image_path = _plot_for_method(method, asset_dir)
        plot_cells.append(Image(str(image_path), width=125 * mm, height=74 * mm) if image_path else Paragraph("Profile plot unavailable", styles["Small"]))
    if plot_cells:
        story.append(Table([plot_cells], colWidths=[130 * mm] * len(plot_cells), style=TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")])) )
        story.append(Spacer(1, 2 * mm))

    parameters = [["Phase", "Space group", "Method", "a", "b", "c", "beta", "Volume", "R-Bragg"]]
    for method in sorted(methods, key=lambda item: item.method):
        for phase in method.phases:
            lattice = phase.lattice
            parameters.append([
                _phase_label(phase),
                phase.space_group,
                method.method,
                _fmt_esd(lattice.get("a").value if lattice.get("a") else None, lattice.get("a").esd if lattice.get("a") else None),
                _fmt_esd(lattice.get("b").value if lattice.get("b") else None, lattice.get("b").esd if lattice.get("b") else None),
                _fmt_esd(lattice.get("c").value if lattice.get("c") else None, lattice.get("c").esd if lattice.get("c") else None),
                _fmt_esd(lattice.get("be").value if lattice.get("be") else None, lattice.get("be").esd if lattice.get("be") else None),
                _fmt_esd(phase.volume.value, phase.volume.esd),
                _fmt(phase.r_bragg.value, 3),
            ])
    story.append(_table(parameters, small=True))
    return story


def _reflection_story(document: ReportDocument, styles):
    story = [PageBreak(), Paragraph("Appendix - phase-resolved reflection lists", styles["ReportSubtitle"])]
    for method in sorted(document.methods, key=lambda item: (item.sample, item.method)):
        phases = parse_inp_phases(method.inp_path)
        phase_by_name = {phase.name: phase for phase in phases}
        for report_phase in method.phases:
            if report_phase.hkl_path is None or not report_phase.hkl_path.exists():
                continue
            try:
                values = np.loadtxt(report_phase.hkl_path)
            except (OSError, ValueError):
                continue
            if values.ndim == 1:
                values = values.reshape(1, -1)
            position = "d-spacing" if method.axis_kind == "d-spacing" else "2theta"
            rows = [["Sample", "Method", "Phase", "h", "k", "l", "Multiplicity", "d", position, "Ip"]]
            for row in values:
                rows.append([method.sample, method.method, _phase_label(report_phase), *[f"{item:.6g}" for item in row[:3]], f"{row[3]:.6g}", f"{row[4]:.8g}", f"{row[5]:.8g}", f"{row[6]:.8g}"])
            story.extend([PageBreak(), Paragraph(f"{method.sample} {method.method} - {_phase_label(report_phase)}", styles["Heading2"]), _table(rows, small=True)])
    return story


def render_report_pdf(document: ReportDocument, output_path: str | Path, include_reflections: bool = False) -> Path:
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    asset_dir = target.parent / ".report_assets"
    asset_dir.mkdir(parents=True, exist_ok=True)
    styles = _styles()
    story = [
        Paragraph("XRD AND NEUTRON DIFFRACTION RIETVELD REFINEMENT REPORT", styles["ReportTitle"]),
        Paragraph(f"{document.methods[0].sample if document.methods else ''} - {document.methods[-1].sample if document.methods else ''}", styles["ReportSubtitle"]),
        Paragraph("Phase-fraction and fitting-index summary", styles["Heading2"]),
        _summary_table(document, styles),
        Spacer(1, 7 * mm),
        Paragraph("All values retain their source semantics. Fixed, calibrated, and locally released phase fractions are reported in the status column.", styles["Small"]),
    ]
    if document.diagnostics:
        story.extend([
            Spacer(1, 5 * mm),
            Paragraph("Diagnostics and traceability checks", styles["Heading2"]),
            _diagnostic_table(document),
        ])
    samples = sorted({item.sample for item in document.methods})
    for sample in samples:
        story.extend(_sample_story(document, sample, asset_dir, styles))
    if include_reflections:
        story.extend(_reflection_story(document, styles))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.drawRightString(PAGE[0] - 15 * mm, 8 * mm, f"Page {doc.page}")
        canvas.restoreState()

    SimpleDocTemplate(
        str(target), pagesize=PAGE, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=10 * mm, bottomMargin=12 * mm,
    ).build(story, onFirstPage=footer, onLaterPages=footer)
    return target


def render_report_excel(document: ReportDocument, output_path: str | Path) -> Path:
    """Render the report workbook through the bundled artifact-tool runtime.

    The report renderer is Python because it also owns the ReportLab output.  The
    workbook itself is authored by ``topas_report_excel.mjs`` so the same export
    path is auditable and does not depend on an implicit openpyxl writer.
    """
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = _excel_payload(document)
    node = _node_executable()
    script = Path(__file__).with_name("topas_report_excel.mjs")
    if not script.exists():
        raise FileNotFoundError(f"Spreadsheet builder is missing: {script}")
    env = os.environ.copy()
    artifact_module = Path(
        os.environ.get(
            "TOPAS_ARTIFACT_TOOL",
            str(Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/@oai/artifact-tool/dist/artifact_tool.mjs"),
        )
    )
    if not artifact_module.exists():
        raise FileNotFoundError(f"Bundled artifact-tool module is missing: {artifact_module}")
    env["TOPAS_ARTIFACT_TOOL"] = str(artifact_module)
    completed = subprocess.run(
        [node, str(script), str(target)],
        input=json.dumps(payload, ensure_ascii=False),
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise RuntimeError(f"artifact-tool workbook export failed: {detail}")
    # artifact-tool emits a verbose inspection sidecar during export; keep the
    # user-facing report directory limited to the requested workbook.
    inspect_sidecar = Path(f"{target}.inspect.ndjson")
    if inspect_sidecar.exists():
        inspect_sidecar.unlink()
    return target


def _node_executable() -> str:
    """Locate the Codex-bundled Node runtime, with a normal Node fallback."""
    bundled = Path(
        str(Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node")
    )
    if bundled.exists():
        return str(bundled)
    found = shutil.which("node")
    if found:
        return found
    raise FileNotFoundError("Node.js is required for artifact-tool workbook export")


def _excel_payload(document: ReportDocument) -> dict:
    summary_rows = []
    parameter_rows = []
    methods = []
    for method in document.methods:
        summary_rows.append(
            {
                "sample": method.sample,
                "method": method.method,
                "r_wp": method.out.r_wp.value if method.out else None,
                "r_exp": method.out.r_exp.value if method.out else None,
                "r_p": method.out.r_p.value if method.out else None,
                "gof": method.out.gof.value if method.out else None,
                "phase_count": len(method.phases),
                "fraction_status": method.fraction_status,
                "candidate": method.candidate_path.as_posix(),
            }
        )
        phase_payload = []
        for phase in method.phases:
            row = {
                "sample": method.sample,
                "method": method.method,
                "phase": _phase_label(phase),
                "space_group": phase.space_group,
                "weight_percent": phase.weight_percent,
                "weight_esd": phase.weight_esd,
                "volume": phase.volume.value,
                "r_bragg": phase.r_bragg.value,
            }
            row.update({key: value.value for key, value in phase.lattice.items()})
            parameter_rows.append(row)
            phase_payload.append(
                {
                    "name": _phase_label(phase),
                    "hkl_path": str(phase.hkl_path) if phase.hkl_path else "",
                }
            )
        methods.append(
            {
                "sample": method.sample,
                "method": method.method,
                "axis_kind": method.axis_kind,
                "profile_xy_path": str(method.profile_xy_path),
                "profile_fit_path": str(method.profile_fit_path),
                "phases": phase_payload,
            }
        )
    diagnostics = [
        {
            "severity": item.severity,
            "code": item.code,
            "message": item.message,
            "sample": item.sample,
            "method": item.method,
            "phase": item.phase,
            "source": item.source,
        }
        for item in document.diagnostics
    ]
    return {
        "summary": summary_rows,
        "parameters": parameter_rows,
        "diagnostics": diagnostics,
        "methods": methods,
    }
