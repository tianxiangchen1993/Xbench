"""by GraphPlan in Origin create workbooks in, Graph pages, apply reference formatting."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from origin_plot_plan import GraphPlan, SeriesPlan, apply_range_overrides, build_graph_plans, omitted_datasets
from origin_plot_style import (
    AXIS_THICKNESS,
    AXIS_TICK_FONT_SIZE,
    AXIS_TITLE_FONT_SIZE,
    CALC_LINE_WIDTH,
    DIFF_LINE_WIDTH,
    FONT_FAMILY,
    LEGEND_FONT_SIZE,
    MAIN_LINE_WIDTH,
    OBS_SYMBOL_SIZE,
    PAGE_HEIGHT,
    PAGE_WIDTH,
)
from origin_total_scattering import (
    DataKind,
    Dataset,
    OriginNativeProgress,
    OriginProgressCallback,
    OriginRenderArtifacts,
    OriginSaveError,
    _legend_text,
    _new_origin_project,
    _origin_native_call,
    _report_progress,
    _safe_sample_basename,
    _spec_for,
)


@dataclass(frozen=True, slots=True)
class _Drawn:
    sheet: Any
    series: SeriesPlan


def graph_image_name(graph_id: str) -> str:
    return f"{graph_id}.png"


def export_graph_png(graph: Any, out_dir: Path, graph_id: str) -> Path | None:
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / graph_image_name(graph_id)
    exported = graph.save_fig(str(out_path.resolve()), type="png", width=1600)
    if not exported:
        return None
    exported_path = Path(exported)
    from PIL import Image

    with Image.open(exported_path) as image:
        rgba = image.convert("RGBA")
    background = Image.new("RGBA", rgba.size, "white")
    background.alpha_composite(rgba)
    background.convert("RGB").save(exported_path)
    return exported_path


def _style_line(plot: Any, color: str, width: float) -> None:
    plot.color = color
    plot.set_float("line.width", width)


def _style_open_observed(plot: Any, color: str) -> None:
    plot.color = color
    plot.symbol_kind = 2
    plot.symbol_interior = 2
    plot.symbol_size = OBS_SYMBOL_SIZE


def _style_plot(plot: Any, series: SeriesPlan) -> None:
    match series.role:
        case "obs":
            _style_open_observed(plot, series.color)
        case "calc":
            _style_line(plot, series.color, CALC_LINE_WIDTH)
        case "diff":
            _style_line(plot, series.color, DIFF_LINE_WIDTH)
        case "line":
            _style_line(plot, series.color, MAIN_LINE_WIDTH)


def _style_layer(layer: Any) -> None:
    """Reference axes: left/bottom ticks, on/right border only, font size 18/22 pt, line width 1.5."""
    layer.lt_exec(
        "layer.x.showAxes=1; layer.y.showAxes=1; layer.x.opposite=1; layer.y.opposite=1; "
        "layer.x.grid=0; layer.y.grid=0; "
        "layer.x.ticks=1; layer.y.ticks=1; layer.x.minorTicks=1; layer.y.minorTicks=1; "
        f"layer.x.thickness={AXIS_THICKNESS:g}; layer.y.thickness={AXIS_THICKNESS:g};"
    )
    layer.lt_exec(
        f"layer.x.label.pt={AXIS_TICK_FONT_SIZE:g}; layer.y.label.pt={AXIS_TICK_FONT_SIZE:g}; "
        f"xb.fsize={AXIS_TITLE_FONT_SIZE:g}; yl.fsize={AXIS_TITLE_FONT_SIZE:g}; "
        f"xb.font=font({FONT_FAMILY}); yl.font=font({FONT_FAMILY}); "
        f"layer.x.label.font=font({FONT_FAMILY}); layer.y.label.font=font({FONT_FAMILY});"
    )


def _format_legend(legend: Any, entries: list[tuple[int, str]], left: float, top: float) -> None:
    legend.text = _legend_text(entries)
    legend.set_float("fsize", LEGEND_FONT_SIZE)
    legend.set_int("showFrame", 0)
    legend.set_int("background", 0)
    legend.set_float("left", min(max(left, 0.0), PAGE_WIDTH))
    legend.set_float("top", min(max(top, 0.0), PAGE_HEIGHT))


def _series_by_dataset(plan: GraphPlan) -> dict[int, list[SeriesPlan]]:
    grouped: dict[int, list[SeriesPlan]] = {}
    for item in plan.series:
        grouped.setdefault(item.dataset_index, []).append(item)
    return grouped


def _load_columns(
    sheet: Any,
    index: int,
    dataset: Dataset,
    plan: GraphPlan,
    sample_label: str,
    sample: str,
    progress_callback: OriginProgressCallback | None,
) -> None:
    spec = _spec_for(dataset.kind, plan.xye_mode)
    columns: list[tuple[int, list[float], str, str, str, str]] = [
        (0, list(dataset.x), "X", spec.x_units, "X", "x")
    ]
    is_fgr = dataset.kind is DataKind.FGR
    names = {
        "obs": ("Gobs" if is_fgr else spec.y_title, "observed"),
        "line": (spec.y_title, "y"),
        "calc": ("Gcalc" if is_fgr else "Ycalc", "calculated"),
        "diff": ("Gdiff_shifted" if is_fgr else "Ydiff_shifted", "difference"),
    }
    for item in _series_by_dataset(plan)[index]:
        _, values = plan.series_arrays(item)
        name, api = names[item.role]
        columns.append((item.column, list(values), name, "", "Y", api))
    if dataset.kind is DataKind.XYE and dataset.y_error is not None and dataset.xye_layout != "rietveld":
        columns.append((2, list(dataset.y_error), "Y Error", "", "E", "error"))
    for position, (column, values, name, units, axis, api) in enumerate(columns, start=1):
        progress = OriginNativeProgress(position, len(columns), dataset.kind, sample, "line", f"from-list-{api}")
        with _origin_native_call(progress_callback, "origin_data_load", progress):
            sheet.from_list(column, values, name, units, sample_label, axis)


def _add_plots(
    layer: Any,
    drawn: list[_Drawn],
    plan: GraphPlan,
    sample: str,
    progress_callback: OriginProgressCallback | None,
) -> list[tuple[int, str]]:
    entries: list[tuple[int, str]] = []
    for counter, item in enumerate(drawn, start=1):
        graph_type = "symbol" if item.series.role == "obs" else "line"
        plot_progress = OriginNativeProgress(counter, len(drawn), plan.kind, sample, graph_type, "plot")
        with _origin_native_call(progress_callback, "origin_plot", plot_progress):
            plot = layer.add_plot(item.sheet, item.series.column, 0, type="s" if item.series.role == "obs" else "l")
        style_progress = OriginNativeProgress(counter, len(drawn), plan.kind, sample, graph_type, "plot-style")
        with _origin_native_call(progress_callback, "origin_style", style_progress):
            _style_plot(plot, item.series)
        entries.append((counter, item.series.legend_label))
    return entries


def _finish_graph(
    graph: Any,
    layer: Any,
    plan: GraphPlan,
    entries: list[tuple[int, str]],
    graph_index: int,
    graph_total: int,
    sample: str,
    progress_callback: OriginProgressCallback | None,
) -> None:
    layer_progress = OriginNativeProgress(graph_index, graph_total, plan.kind, sample, "line", "layer-style")
    with _origin_native_call(progress_callback, "origin_style", layer_progress):
        layer.axis("x").title = plan.x_title
        layer.axis("y").title = plan.y_title
        _style_layer(layer)
    range_progress = OriginNativeProgress(graph_index, graph_total, plan.kind, sample, "line", "axis-range")
    with _origin_native_call(progress_callback, "origin_style", range_progress):
        layer.set_xlim(*plan.x_range)
        layer.set_ylim(*plan.y_range)
    legend_progress = OriginNativeProgress(graph_index, graph_total, plan.kind, sample, "line", "legend")
    with _origin_native_call(progress_callback, "origin_style", legend_progress):
        layer.lt_exec("legend -r")
        legend = layer.label("Legend")
        if legend is not None:
            if len(entries) <= 1:
                legend.remove()
            else:
                left, top = plan.legend_position
                _format_legend(legend, entries, left, top)
    graph.name = plan.origin_name


def build_origin_project(
    op: Any,
    root: Path,
    datasets: list[Dataset],
    output: Path | None,
    *,
    sample_name_overrides: Mapping[str, str] | None,
    preview_dir: Path | None,
    save_project: bool,
    compose: bool = True,
    plot_ranges: Mapping[str, Mapping[str, tuple[float, float, float]]] | None = None,
    progress_callback: OriginProgressCallback | None = None,
) -> OriginRenderArtifacts:
    plans = apply_range_overrides(build_graph_plans(datasets, sample_name_overrides), plot_ranges)
    from origin_report import check_axes, merge_panel, plan_report
    if not plans:
        raise ValueError("No graphs to plot")
    if plot_ranges and set(plot_ranges) - {p.graph_id for p in plans}:
        raise ValueError("Selected graph pages changed, Review axis limits")
    panels = plan_report(plans).panels if compose else ()
    for dataset in omitted_datasets(datasets, plans):
        _report_progress(progress_callback, "origin_omitted",
                         f"Not plotted, sample name already used by another file: {dataset.path}")
    _report_progress(progress_callback, "origin_new_project")
    default_book = _new_origin_project(op)
    _report_progress(progress_callback, "origin_build_workbooks_graphs")
    previews: dict[str, Path] = {}
    page_names: dict[str, str] = {}
    drawn_by_id: dict[str, list[_Drawn]] = {}

    for graph_index, plan in enumerate(plans, start=1):
        sample = _safe_sample_basename(plan.members[0].path)
        graph_total = len(plans)
        if plan.zoom_of is None:
            workbook_progress = OriginNativeProgress(graph_index, graph_total, plan.kind, sample, "line", "workbook")
            with _origin_native_call(progress_callback, "origin_workbook", workbook_progress):
                if default_book is None:
                    book: Any = op.new_book("w", lname=plan.title)
                else:
                    book = default_book
                    book.lname = plan.title
                    default_book = None
            sheets: dict[int, Any] = {}
            for index, dataset in enumerate(plan.members):
                sheet_progress = OriginNativeProgress(index + 1, len(plan.members), plan.kind, sample, "line", "sheet")
                with _origin_native_call(progress_callback, "origin_sheet", sheet_progress):
                    sheet = book[0] if index == 0 else book.add_sheet()
                    sheet.lname = dataset.path.stem
                sheets[index] = sheet
                label = next(s.legend_label for s in plan.series if s.dataset_index == index)
                _load_columns(sheet, index, dataset, plan, label, _safe_sample_basename(dataset.path), progress_callback)
            drawn = [_Drawn(sheets[item.dataset_index], item) for item in plan.series]
            drawn_by_id[plan.graph_id] = drawn
        else:
            drawn = drawn_by_id[plan.zoom_of]

        graph_progress = OriginNativeProgress(graph_index, graph_total, plan.kind, sample, "line", "graph")
        with _origin_native_call(progress_callback, "origin_graph", graph_progress):
            graph: Any = op.new_graph(lname=plan.title, template="line")
        page_progress = OriginNativeProgress(graph_index, graph_total, plan.kind, sample, "line", "page")
        with _origin_native_call(progress_callback, "origin_page", page_progress):
            layer: Any = graph[0]
        entries = _add_plots(layer, drawn, plan, sample, progress_callback)
        _finish_graph(graph, layer, plan, entries, graph_index, graph_total, sample, progress_callback)
        if graph.name != plan.origin_name:
            raise RuntimeError(f"Origin Unexpected graph name  {plan.origin_name} → {graph.name}")
        check_axes(graph, plan, plot_ranges)
        page_names[plan.origin_name] = plan.graph_id

        if preview_dir is not None:
            _report_progress(progress_callback, "origin_render_preview")
            render_progress = OriginNativeProgress(graph_index, graph_total, plan.kind, sample, "line", "preview")
            with _origin_native_call(progress_callback, "origin_render", render_progress):
                preview_path = export_graph_png(graph, preview_dir, plan.graph_id)
            if preview_path is None:
                raise RuntimeError(f"Cannot export graph  {plan.title}")
            previews[plan.graph_id] = preview_path

    for panel in panels:
        if progress_callback:
            progress_callback("origin_merge", f"{panel.title}  {panel.rows} × {panel.cols}")
        page = merge_panel(op, panel, plot_ranges)
        page_names[panel.origin_name] = panel.graph_id
        if preview_dir is not None:
            path = export_graph_png(page, preview_dir, panel.graph_id)
            if path is None:
                raise RuntimeError(f"Cannot export combined page  {panel.title}")
            previews[panel.graph_id] = path
    if save_project:
        if output is None:
            raise ValueError("save_project=True requires output")
        output.parent.mkdir(parents=True, exist_ok=True)
        _report_progress(progress_callback, "origin_save")
        if not op.save(str(output.resolve())):
            raise OriginSaveError(output)
    return OriginRenderArtifacts(preview_images=previews, exported_images={}, page_names=page_names, plans=[*plans, *panels])
