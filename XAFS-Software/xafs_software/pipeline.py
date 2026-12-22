"""Top-level pipeline orchestrator.

:func:`run_pipeline` ties discovery, analysis, plotting, and report
generation together in a single call.  OriginPro export is optional and
triggered by either the config file or the *generate_origin* flag.

Set *origin_only* to produce the OriginPro project and its merged PNGs:
no analysis figures, LCF tables or Markdown/DOCX/PPTX report. The Origin
export reads the raw sample files directly, so it does not depend on any
of the skipped steps.
"""

from __future__ import annotations

from pathlib import Path

from .analysis import analyze_sample
from .config import load_config
from .discovery import discover_samples
from .lcf import write_lcf_outputs
from .models import PipelineResult
from .plots import write_fitting_figures, write_overview_figure, write_wavelet_figures, write_xanes_figures
from .report import build_pipeline_result, write_report
from .xas_edges import annotate_xanes_edges


def run_pipeline(
    config_path: str | Path | None = None,
    data_root: str | Path | None = None,
    output_root: str | Path | None = None,
    generate_origin: bool | None = None,
    origin_only: bool = False,
) -> PipelineResult:
    config = load_config(config_path)
    project = config["project"]
    data_dir = Path(data_root or project["data_root"])
    out_dir = Path(output_root or project["output_root"])

    excluded = set(config.get("discovery", {}).get("exclude_dirs", []))
    samples = discover_samples(data_dir, excluded)

    results = []
    for sample in samples:
        result = analyze_sample(sample, config.get("lcf", {}))
        annotate_xanes_edges(result, config.get("xas", {}))
        if not origin_only:
            write_overview_figure(result, out_dir / "figures", config.get("plots", {}))
            write_xanes_figures(result, out_dir / "figures", config.get("plots", {}))
            write_wavelet_figures(result, out_dir / "figures", config.get("plots", {}))
            write_fitting_figures(result, out_dir / "figures", config.get("plots", {}))
            write_lcf_outputs(result, out_dir, config.get("lcf", {}), config.get("plots", {}))
        results.append(result)

    project_artifacts: list[Path] = []
    origin_config = config.get("origin", {})
    should_generate_origin = bool(origin_config.get("enabled", False)) if generate_origin is None else generate_origin
    if origin_only:
        should_generate_origin = True
    if should_generate_origin:
        from .origin_project import OriginProjectError, write_origin_project

        try:
            images: list[Path] = []
            project_artifacts.append(
                write_origin_project(results, out_dir, origin_config, config.get("plots", {}), exported_images=images)
            )
            project_artifacts.extend(images)
        except OriginProjectError as exc:
            message = f"Origin project skipped: {exc}"
            if results:
                for result in results:
                    result.warnings.append(message)
            else:
                print(message)

    if origin_only:
        return build_pipeline_result(results, None, None, project_artifacts)

    report_config = config.get("report", {})
    report_name = str(report_config.get("name", "xafs_report.md"))
    report_path, manifest_path, report_artifacts = write_report(results, out_dir, report_name, project_artifacts, report_config)
    return build_pipeline_result(results, report_path, manifest_path, project_artifacts + report_artifacts)
