"""Optional OriginPro project export adapter.

This module creates an OriginPro ``.opju`` project file from pipeline
results.  It is imported lazily so the core pipeline remains testable
without an OriginPro licence.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from . import fitting, origin_panels, style
from .lcf import read_lcf_file
from .models import SampleResult
from .readers import numeric_xy_series, read_table
from .utils import find_column
from .xas_edges import calculate_xanes_xlim, get_xanes_entry


class OriginProjectError(RuntimeError):
    pass


@dataclass(frozen=True)
class OriginSheet:
    sample: str
    role: str
    title: str
    path: Path
    frame: pd.DataFrame
    x_column: str | None
    y_coordinate_column: str | None
    y_columns: list[str]
    z_columns: list[str]
    x_label: str
    z_label: str | None = None
    xanes_entry: dict[str, Any] | None = None
    y_axis_label: str = "Intensity (a.u.)"
    label_stem: str = ""
    # Fit exports: the (sample, k weight) dataset this sheet belongs to and
    # its weight, so k2 and k3 exports graph separately with matching axes.
    fit_label: str = ""
    k_weight: int = style.DEFAULT_K_WEIGHT

    @property
    def stem(self) -> str:
        """Name used in Origin labels; unique across same-named sibling files."""
        return self.label_stem or self.path.stem


DEFAULT_Y_LABEL = "Intensity (a.u.)"

# (x-column candidates, data-column candidates, axis kind).  Labels and ranges
# are built per run from the configured k weight and k/R ranges.
FIT_SPECS: dict[str, tuple[tuple[str, ...], tuple[str, ...], str]] = {
    "fit_k": (("k",), ("chi",), "k"),
    "fit_rmag": (("r",), ("chir_mag", "chirmag"), "r"),
    "fit_rre": (("r",), ("chir_re", "chirre"), "r"),
}
DATA_COLOR = style.DATA_COLOR
FIT_COLOR = style.FIT_COLOR
DATA_SYMBOL_CIRCLE = (2, 1, 4)  # open circle: LabTalk -kf 1 = open (0 = solid), size 4
DATA_SYMBOL_SQUARE = (1, 1, 4)  # open square: LabTalk -kf 1 = open (0 = solid), size 4
ORIGIN_LINE_WIDTH = style.LINE_WIDTH
LABTALK_LINE_WIDTH_UNITS_PER_POINT = 500

# Which configured range and tick step each role's x axis uses.
ROLE_X_AXIS: dict[str, str] = {
    "k_space": "k",
    "r_magnitude": "r",
    "r_real": "r",
}
ROLE_X_INC: dict[str, float] = {
    "k_space": style.K_TICK_STEP,
    "r_magnitude": style.R_TICK_STEP,
    "r_real": style.R_TICK_STEP,
}
# roles whose y axis starts at zero
ZERO_FLOOR_ROLES = {"xanes", "r_magnitude"}
WT_CONTOUR_PLOT_TYPE = 243
WT_COLOR_LEVELS = 30
# The exported figures colour the wavelet map with the matplotlib colormap named
# by ``plots.wt_cmap``.  Origin has no such colormap built in, so the same one is
# written out as a JASC palette file and installed into Origin's palette folder.
# The prefix keeps a user's own palettes safe from being overwritten.
WT_PALETTE_PREFIX = "XAFS_"
WT_PALETTE_FALLBACK = "Maple"
DEFAULT_WT_CMAP = "magma"

# role -> (title, x-column candidates, columns never plotted as y, axis kind,
# plot?).  Axis labels are built from the axis kind and the file's k weight so
# the Origin graph is labelled exactly like the exported figure.
ROLE_SPECS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...], str, bool]] = {
    "xanes": ("XANES", ("energy",), (), "energy", True),
    "derivative": ("Derivative XANES", ("energy",), (), "derivative", True),
    "k_space": ("k-space", ("k",), ("energy",), "k", True),
    "r_magnitude": ("R-space magnitude", ("r",), (), "r_mag", True),
    "r_real": ("R-space real", ("r",), (), "r_re", True),
    "wavelet": ("Wavelet", (), (), "none", False),
    "fit_table": ("Fit table", (), (), "none", False),
    "lcf": ("LCF", ("energy",), ("source_file", "data_point"), "energy", True),
    "lcf_sequence": ("LCF sequence", (), (), "none", False),
    "paths": ("Paths", (), (), "none", False),
    "project": ("Project file", (), (), "none", False),
}

# axis kind -> which configured range drives the x axis ("" = leave to Origin)
AXIS_X_RANGE_KEY: dict[str, str] = {"k": "k", "r_mag": "r", "r_re": "r"}


def _axis_x_label(kind: str) -> str:
    if kind == "k":
        return style.k_axis_label("origin")
    if kind in {"r_mag", "r_re"}:
        return style.r_axis_label("origin")
    if kind in {"energy", "derivative"}:
        return style.ENERGY_LABEL["origin"]
    return "x"


def _axis_y_label(kind: str, weight: int) -> str:
    if kind == "k":
        return style.kchi_label(weight, "origin")
    if kind == "r_mag":
        return style.chir_magnitude_label(weight, "origin")
    if kind == "r_re":
        return style.chir_real_label(weight, "origin")
    if kind == "energy":
        return style.XANES_Y_LABEL["origin"]
    if kind == "derivative":
        return style.DERIVATIVE_Y_LABEL["origin"]
    return DEFAULT_Y_LABEL


@dataclass(frozen=True)
class OriginStyle:
    """Axis ranges and the wavelet palette resolved once per export."""

    k_range: tuple[float, float]
    r_range: tuple[float, float]
    wt_k_range: tuple[float, float]
    wt_r_range: tuple[float, float]
    palette: str | None = None

    def x_range(self, kind: str) -> tuple[float, float] | None:
        key = AXIS_X_RANGE_KEY.get(kind)
        if key == "k":
            return self.k_range
        if key == "r":
            return self.r_range
        return None


def _origin_style(plot_config: dict[str, Any] | None, palette: str | None = None) -> OriginStyle:
    config = plot_config or {}
    return OriginStyle(
        k_range=style.k_range(config),
        r_range=style.r_range(config),
        wt_k_range=style.wt_k_range(config),
        wt_r_range=style.wt_r_range(config),
        palette=palette,
    )


FitRegistry = dict[tuple[str, str], dict[str, tuple[Any, OriginSheet]]]


def write_origin_project(
    results: list[SampleResult],
    output_root: str | Path,
    origin_config: dict[str, Any] | None = None,
    plot_config: dict[str, Any] | None = None,
    *,
    exported_images: list[Path] | None = None,
) -> Path:
    config = origin_config or {}
    project_path = Path(output_root) / "origin" / str(config.get("filename", "xafs_project.opju"))
    project_path.parent.mkdir(parents=True, exist_ok=True)

    sheets = _disambiguate_sheet_labels(list(_collect_sheets(results, plot_config)))
    if not sheets:
        raise OriginProjectError("No tabular sample data found for OriginPro export.")

    try:
        import originpro as op
    except ImportError as exc:
        raise OriginProjectError("OriginPro export requires OriginPro and the 'originpro' Python package.") from exc

    try:
        op.set_show(bool(config.get("show_app", True)))
        op.new(asksave=bool(config.get("new_project_asksave", True)))
        palette = _install_wavelet_palette(op, plot_config or {}, results)
        origin_style = _origin_style(plot_config, palette)
        fit_registry: FitRegistry = {}
        written: list[tuple[Any, OriginSheet]] = []
        for sheet in sheets:
            wks = _write_sheet(op, sheet, fit_registry, origin_style)
            if wks is not None:
                written.append((wks, sheet))
        _plot_fit_graphs(op, fit_registry, origin_style)
        merged = []
        if config.get("merged_panels", True):
            limits = config.get("merged_r_range")
            if isinstance(limits, (tuple, list)) and len(limits) == 2:
                origin_style = replace(origin_style, r_range=style.valid_range(*limits) or origin_style.r_range)
            merged = _plot_merged_graphs(op, written, fit_registry, origin_style)
        if not op.save(str(project_path.resolve())):
            from datetime import datetime

            stamped = project_path.with_name(
                f"{project_path.stem}_{datetime.now():%Y%m%d_%H%M%S}{project_path.suffix}"
            )
            if not op.save(str(stamped.resolve())):
                raise OriginProjectError(
                    f"OriginPro did not save the project: {project_path} "
                    "(is a previous export still open in Origin?)"
                )
            project_path = stamped
    except OriginProjectError:
        raise
    except Exception as exc:
        raise OriginProjectError(str(exc)) from exc

    # A failed image export must not discard an already saved editable project.
    if merged and config.get("export_merged_png", True):
        images = origin_panels.export_pngs(
            merged, project_path.parent / "merged_png", (plot_config or {}).get("dpi", 600),
            results[0].warnings,
        )
        if exported_images is not None:
            exported_images.extend(images)
    return project_path


def _collect_sheets(results: list[SampleResult], plot_config: dict[str, Any] | None = None) -> list[OriginSheet]:
    sheets: list[OriginSheet] = []
    for result in results:
        fit_by_path = fitting.fit_dataset_by_path(result.sample.files, plot_config)
        companion = result.sample.first("k_space")
        companion_weight = style.k_weight(plot_config, companion) if companion is not None else None
        for role, files in sorted(result.sample.files.items()):
            if role == "project":
                continue
            title, x_columns, skip_y_columns, axis_kind, _plot = ROLE_SPECS.get(
                role, (role, (), (), "none", False)
            )
            x_label = _axis_x_label(axis_kind)
            for path in files:
                if role == "lcf_sequence":
                    continue
                try:
                    if role == "lcf":
                        _summary, frame = read_lcf_file(path)
                    else:
                        frame = read_table(path)
                except Exception as exc:
                    result.warnings.append(f"Origin export skipped {path.name}: {exc}")
                    continue
                if role == "wavelet":
                    sheets.extend(_collect_wavelet_sheets(result, path, frame))
                    continue
                series = numeric_xy_series(frame, x_columns=x_columns, skip_y_columns=skip_y_columns)
                x_column = find_column(frame, x_columns) or _first_numeric_column(frame)
                dataset = fit_by_path.get(Path(path))
                if dataset is not None:
                    weight = dataset.weight
                elif role in ("r_magnitude", "r_real") and style.explicit_k_weight(path) is None and companion_weight is not None:
                    weight = companion_weight
                else:
                    weight = style.k_weight(plot_config, path)
                y_label = _axis_y_label(axis_kind, weight)
                sheets.append(
                    OriginSheet(
                        sample=result.sample.name,
                        role=role,
                        title=title,
                        path=Path(path),
                        frame=frame,
                        x_column=x_column,
                        y_coordinate_column=None,
                        y_columns=[label for label, _x, _y in series],
                        z_columns=[],
                        x_label=x_label,
                        xanes_entry=get_xanes_entry(result, path, role),
                        y_axis_label=y_label,
                        fit_label=dataset.label if dataset is not None else "",
                        k_weight=weight,
                    )
                )
    return sheets


def _disambiguate_sheet_labels(sheets: list[OriginSheet]) -> list[OriginSheet]:
    """Keep Origin worksheet and graph names unique.

    Athena names every export ``marked``, so a folder holding ``marked.chik3``
    and ``marked.chik2`` would otherwise produce two worksheets with the same
    long name.  Colliding sheets get the file extension appended.
    """
    counts: dict[tuple[str, str, str], int] = {}
    for sheet in sheets:
        key = (sheet.sample, sheet.role, sheet.path.stem)
        counts[key] = counts.get(key, 0) + 1
    resolved: list[OriginSheet] = []
    used: set[tuple[str, str, str]] = set()
    for sheet in sheets:
        key = (sheet.sample, sheet.role, sheet.path.stem)
        label_stem = sheet.label_stem
        if counts[key] > 1:
            suffix = sheet.path.suffix.lstrip(".")
            label_stem = f"{sheet.path.stem}_{suffix}" if suffix else sheet.path.stem
        # Same-named exports in different subfolders (k2/Example.rmag next to
        # k3/Example.rmag) still collide after the suffix; number them so one
        # worksheet cannot silently stand in for another in Origin.
        unique = (sheet.sample, sheet.role, label_stem or sheet.path.stem)
        counter = 2
        while unique in used:
            label_stem = f"{unique[2]}_{counter}"
            unique = (sheet.sample, sheet.role, label_stem)
            counter += 1
        used.add(unique)
        resolved.append(replace(sheet, label_stem=label_stem) if label_stem else sheet)
    return resolved


def _write_sheet(
    op: Any,
    sheet: OriginSheet,
    fit_registry: FitRegistry | None = None,
    origin_style: OriginStyle | None = None,
) -> Any:
    frame, original_columns, short_columns, column_map = _origin_frame(sheet.frame)
    x_column = _mapped_column(sheet.x_column, column_map)
    y_coordinate_column = _mapped_column(sheet.y_coordinate_column, column_map)
    y_columns = [_mapped_column(column, column_map) or column for column in sheet.y_columns]
    z_columns = [_mapped_column(column, column_map) or column for column in sheet.z_columns]
    x_plot_column = _origin_column_index(x_column, short_columns)

    wks = op.new_sheet(lname=_origin_label(sheet.sample, sheet.role, sheet.stem))
    if wks is None:
        raise OriginProjectError(f"Could not create Origin worksheet for {sheet.path.name}")
    wks.from_df(frame)
    _verify_sheet_write(wks, frame, sheet)
    _set_origin_column_labels(wks, short_columns, original_columns)
    header_rows = getattr(wks, "header_rows", None)
    if callable(header_rows):
        try:
            header_rows("luc")
        except Exception:
            pass
    _set_axis_designations(wks, frame, x_column, y_coordinate_column, y_columns, z_columns)

    if _should_plot(sheet):
        graph = op.new_graph(lname=_origin_label(sheet.sample, sheet.title, sheet.stem))
        if graph is None:
            raise OriginProjectError(f"Could not create Origin graph for {sheet.path.name}")
        layer = graph[0]
        plots = []
        plotted_columns = []
        for y_column, original_column in zip(y_columns, sheet.y_columns):
            y_plot_column = _origin_column_index(y_column, short_columns)
            if y_plot_column is None:
                continue
            plot = layer.add_plot(
                wks,
                coly=y_plot_column,
                colx=x_plot_column if x_plot_column is not None else 0,
                type="l",
            )
            plots.append(plot)
            plotted_columns.append(original_column)
            _apply_line_style(plot, original_column, len(plotted_columns) - 1)
        _group_line_plots(layer)
        for index, plot in enumerate(_layer_plots(layer, plots)[: len(plotted_columns)]):
            _apply_line_style(plot, plotted_columns[index], index)
        _style_line_layer(layer, sheet.x_label, sheet.y_axis_label, plotted_columns)
        layer.rescale()
        resolved = origin_style or _origin_style(None)
        x_range = resolved.x_range(_sheet_axis_kind(sheet))
        if x_range is not None:
            _lt_exec(layer, f"layer.x.from={x_range[0]:g}; layer.x.to={x_range[1]:g};")
        x_inc = ROLE_X_INC.get(sheet.role)
        if x_inc is not None:
            _lt_exec(layer, f"layer.x.inc={x_inc:g};")
        if sheet.role in ZERO_FLOOR_ROLES and sheet.role != "xanes":
            _lt_exec(layer, "layer.y.from=0;")
        _apply_origin_xanes_xlim(layer, sheet, frame, x_column, y_columns)
        _style_legend(layer)
    elif sheet.role in FIT_SPECS:
        if fit_registry is not None:
            fit_registry.setdefault((sheet.sample, sheet.fit_label or sheet.stem), {})[sheet.role] = (wks, sheet)
    elif sheet.role == "wavelet":
        # Keep the XYZ worksheet for inspection, and share one editable
        # matrix between the individual and merged plots for regular maps.
        matrix = _wavelet_matrix(op, sheet)
        if matrix is not None:
            wks = matrix
        _plot_wavelet_sheet(op, wks, sheet, origin_style or _origin_style(None))
    return wks


def _fit_plot_indices(sheet: OriginSheet) -> tuple[int, int, int] | None:
    """Positional (x, data, fit) column indices for an Artemis fit sheet."""
    x_names, y_names, _axis_kind = FIT_SPECS[sheet.role]
    frame = sheet.frame
    _frame, _original, short_columns, column_map = _origin_frame(frame)
    x_col = find_column(frame, x_names) or (str(frame.columns[0]) if len(frame.columns) else None)
    y_col = find_column(frame, y_names)
    fit_col = find_column(frame, ("fit",))
    if x_col is None or y_col is None or fit_col is None:
        return None
    indices = tuple(
        _origin_column_index(_mapped_column(column, column_map), short_columns)
        for column in (x_col, y_col, fit_col)
    )
    if any(index is None for index in indices):
        return None
    return indices  # type: ignore[return-value]


def _style_plot(
    plot: Any,
    color: str,
    symbol: tuple[int, int, int] | None = None,
    line_width: float | None = None,
) -> None:
    """Style a plot via originpro Plot properties (set_cmd does not exist)."""
    if plot is None:
        return
    try:
        plot.color = color
    except Exception:
        pass
    if symbol is not None:
        kind, interior, size = symbol
        # interior last: size/kind changes can reset the symbol construction
        for attribute, value in (
            ("symbol_kind", kind),
            ("symbol_size", size),
            ("symbol_interior", interior),
        ):
            try:
                setattr(plot, attribute, value)
            except Exception:
                pass
        try:
            _lt_exec(plot, f"set {plot.lt_range()} -k {kind} -kf {interior} -z {size};")
        except Exception:
            pass
        set_int = getattr(plot, "set_int", None)
        if callable(set_int):
            for key, value in (
                ("symbol.kind", kind),
                ("symbol.size", size),
                ("symbol.interior", interior),
            ):
                try:
                    set_int(key, value)
                except Exception:
                    pass
    if line_width is not None:
        set_float = getattr(plot, "set_float", None)
        if callable(set_float):
            try:
                set_float("line.width", line_width)
            except Exception:
                pass
        try:
            line_width_units = int(line_width * LABTALK_LINE_WIDTH_UNITS_PER_POINT)
            _lt_exec(plot, f"set {plot.lt_range()} -w {line_width_units};", raise_errors=True)
        except Exception:
            pass


def _add_fit_pair(
    op: Any, layer: Any, wks: Any, sheet: OriginSheet, symbol: tuple[int, int, int],
    *, merged: bool = False,
) -> bool:
    """Add Data (open symbols) + Fit (blue line) plots for one fit sheet."""
    indices = _fit_plot_indices(sheet)
    if indices is None:
        return False
    x_index, y_index, fit_index = indices
    data_plot = layer.add_plot(wks, coly=y_index, colx=x_index, type="s")
    _style_plot(data_plot, "#0075FF" if merged else DATA_COLOR, symbol=symbol)
    _lt_set_symbol(op, wks, y_index, symbol)
    fit_plot = layer.add_plot(wks, coly=fit_index, colx=x_index, type="l")
    _style_plot(fit_plot, "#FF0000" if merged else FIT_COLOR, line_width=1.15 if merged else ORIGIN_LINE_WIDTH)
    return True


def _lt_set_symbol(op: Any, wks: Any, column_index: int, symbol: tuple[int, int, int]) -> None:
    """LabTalk fallback: style the dataset's plots via 'set <range>'."""
    kind, interior, size = symbol
    lt = getattr(op, "lt_exec", None)
    lt_range = getattr(wks, "lt_range", None)
    if not callable(lt) or not callable(lt_range):
        return
    try:
        sheet_range = wks.lt_range(False)
        lt(f"set {sheet_range}!{column_index + 1} -k {kind} -kf {interior} -z {size};")
    except Exception:
        pass


def _plot_fit_graphs(op: Any, fit_registry: FitRegistry, origin_style: OriginStyle | None = None) -> None:
    """One k-space fit graph per dataset; magnitude+real combined in R-space."""
    resolved = origin_style or _origin_style(None)
    for (sample, stem), roles in fit_registry.items():
        if "fit_k" in roles:
            wks, sheet = roles["fit_k"]
            if _fit_plot_indices(sheet) is not None:
                graph = op.new_graph(lname=_origin_label(sample, "EXAFS fit k", stem))
                if graph is not None:
                    layer = graph[0]
                    _add_fit_pair(op, layer, wks, sheet, DATA_SYMBOL_CIRCLE)
                    weight = sheet.k_weight
                    x_range = resolved.k_range
                    _style_line_layer(
                        layer, _axis_x_label("k"), _axis_y_label("k", weight), ["Data", "Fit"]
                    )
                    _rescale_layer(layer)
                    _lt_exec(layer, f"layer.x.from={x_range[0]:g}; layer.x.to={x_range[1]:g};")
                    _lt_exec(layer, f"layer.x.inc={style.K_TICK_STEP:g};")
                    _style_legend(layer)

        r_roles = [role for role in ("fit_rmag", "fit_rre") if role in roles]
        r_roles = [role for role in r_roles if _fit_plot_indices(roles[role][1]) is not None]
        if not r_roles:
            continue
        graph = op.new_graph(lname=_origin_label(sample, "EXAFS fit R", stem))
        if graph is None:
            continue
        layer = graph[0]
        legend_lines: list[str] = []
        plot_index = 0
        for role in r_roles:
            wks, sheet = roles[role]
            symbol = DATA_SYMBOL_CIRCLE if role == "fit_rmag" else DATA_SYMBOL_SQUARE
            prefix = "|chi(R)|" if role == "fit_rmag" else "Re[chi(R)]"
            if _add_fit_pair(op, layer, wks, sheet, symbol):
                legend_lines.append(rf"\l({plot_index + 1}) {prefix} Data")
                legend_lines.append(rf"\l({plot_index + 2}) {prefix} Fit")
                plot_index += 2
        weight = roles[r_roles[0]][1].k_weight
        x_range = resolved.r_range
        _style_line_layer(layer, _axis_x_label("r_mag"), _axis_y_label("r_mag", weight), None)
        _set_legend_text(layer, legend_lines)
        _rescale_layer(layer)
        _lt_exec(layer, f"layer.x.from={x_range[0]:g}; layer.x.to={x_range[1]:g};")
        _lt_exec(layer, f"layer.x.inc={style.R_TICK_STEP:g};")
        _style_legend(layer)


def _rescale_layer(layer: Any) -> None:
    try:
        layer.rescale()
    except Exception:
        pass


def _collect_wavelet_sheets(result: SampleResult, path: Path, frame: pd.DataFrame) -> list[OriginSheet]:
    x_column = find_column(frame, ("x", "k"))
    y_column = find_column(frame, ("y", "r"))
    if x_column is None or y_column is None:
        result.warnings.append(f"Origin WT export skipped {Path(path).name}: missing x/y coordinate columns")
        return []

    numeric = frame.apply(pd.to_numeric, errors="coerce")
    z_columns = [
        str(column)
        for column in frame.columns
        if str(column) not in {x_column, y_column} and pd.Series(numeric[column]).notna().sum() >= 2
    ]

    if not z_columns:
        return []
    data = {x_column: numeric[x_column], y_column: numeric[y_column]}
    for z_column in z_columns:
        data[z_column] = numeric[z_column]
    wt_frame = pd.DataFrame(data).dropna(subset=[x_column, y_column])
    if wt_frame.empty:
        return []
    return [
        OriginSheet(
            sample=result.sample.name,
            role="wavelet",
            title="Wavelet",
            path=Path(path),
            frame=wt_frame,
            x_column=x_column,
            y_coordinate_column=y_column,
            y_columns=[],
            z_columns=z_columns,
            x_label=r"k (Å\+(-1))",
        )
    ]


def _origin_frame(frame: pd.DataFrame) -> tuple[pd.DataFrame, list[str], list[str], dict[str, str]]:
    origin_frame = frame.copy()
    original_columns = [str(column) for column in origin_frame.columns]
    short_columns = [f"C{index}" for index in range(1, len(original_columns) + 1)]
    origin_frame.columns = short_columns
    return origin_frame, original_columns, short_columns, dict(zip(original_columns, short_columns))


def _mapped_column(column: str | None, column_map: dict[str, str]) -> str | None:
    if column is None:
        return None
    return column_map.get(str(column), str(column))


def _origin_column_index(column: str | None, columns: list[str]) -> int | None:
    if column is None:
        return None
    try:
        return columns.index(str(column))
    except ValueError:
        return None


def _verify_sheet_write(wks: Any, frame: pd.DataFrame, sheet: OriginSheet) -> None:
    """Read the worksheet back and stop if Origin stored something else.

    Wiki rule (originpro-code-rules.md): verify columns, rows and values
    immediately after writing, never draw from a sheet that failed.
    """
    to_df = getattr(wks, "to_df", None)
    if not callable(to_df):
        return
    try:
        back = to_df()
    except Exception:
        return
    if back is None or len(back.columns) < len(frame.columns) or len(back) < len(frame):
        raise OriginProjectError(
            f"Origin worksheet readback mismatch for {sheet.path.name}: "
            f"wrote {frame.shape}, read {getattr(back, 'shape', None)}"
        )
    for index, column in enumerate(frame.columns):
        expected = pd.to_numeric(frame[column], errors="coerce")
        if not expected.notna().any():
            continue
        actual = pd.to_numeric(back.iloc[: len(frame), index], errors="coerce")
        if not np.allclose(expected.fillna(0.0), actual.fillna(0.0), rtol=1e-6, atol=1e-12):
            raise OriginProjectError(
                f"Origin worksheet readback value mismatch for {sheet.path.name} "
                f"column {column}"
            )


def _set_origin_column_labels(wks: Any, short_columns: list[str], original_columns: list[str]) -> None:
    set_labels = getattr(wks, "set_labels", None)
    if not callable(set_labels):
        return
    for labels, label_type in ((short_columns, "G"), (original_columns, "L"), (original_columns, "C")):
        try:
            set_labels(labels, label_type)
        except Exception:
            pass


def _set_axis_designations(
    wks: Any,
    frame: pd.DataFrame,
    x_column: str | None,
    y_coordinate_column: str | None,
    y_columns: list[str],
    z_columns: list[str],
) -> None:
    columns = [str(column) for column in frame.columns]
    y_set = set(y_columns)
    z_set = set(z_columns)
    spec = []
    for column in columns:
        if x_column is not None and column == x_column:
            spec.append("x")
        elif y_coordinate_column is not None and column == y_coordinate_column:
            spec.append("y")
        elif column in z_set:
            spec.append("z")
        elif column in y_set:
            spec.append("y")
        else:
            spec.append("n")
    if spec:
        wks.cols_axis("".join(spec), c1=0, c2=len(spec) - 1, repeat=False)


def _should_plot(sheet: OriginSheet) -> bool:
    spec = ROLE_SPECS.get(sheet.role)
    return bool(spec and spec[4] and sheet.x_column and sheet.y_columns)


def _sheet_axis_kind(sheet: OriginSheet) -> str:
    spec = ROLE_SPECS.get(sheet.role)
    return spec[3] if spec else "none"


# Shared with the exported figures so curve N is the same colour in both.
LINE_PALETTE = style.LINE_PALETTE
LINE_WIDTH = ORIGIN_LINE_WIDTH


def _apply_line_style(plot: Any, column: str, index: int) -> None:
    _style_plot(plot, _color_for_column(column, index), line_width=LINE_WIDTH)


def _group_line_plots(layer: Any) -> None:
    for method in ("group", "group_plots"):
        action = getattr(layer, method, None)
        if callable(action):
            try:
                action()
                return
            except Exception:
                pass
    _lt_exec(layer, "layer -g;")


def _layer_plots(layer: Any, fallback: list[Any]) -> list[Any]:
    for method in ("plot_list", "plots"):
        action = getattr(layer, method, None)
        if callable(action):
            try:
                plot_result = action()
                if isinstance(plot_result, list):
                    plots = plot_result
                elif isinstance(plot_result, tuple):
                    plots = list(plot_result)
                else:
                    continue
                if plots:
                    return plots
            except Exception:
                pass
    return fallback


def _style_line_layer(
    layer: Any,
    x_label: str,
    y_label: str = DEFAULT_Y_LABEL,
    legend_labels: list[str] | None = None,
) -> None:
    for command in [
        "legend -r;",
        f'label -xb "{x_label}";',
        f'label -yl "{y_label}";',
        "layer.x.grid=0; layer.y.grid=0; layer.x.mgrid=0; layer.y.mgrid=0;",
        "layer.x.opposite=1; layer.y.opposite=1;",
    ]:
        _lt_exec(layer, command)
    _style_legend(layer)
    labels = [_legend_escape(label) for label in (legend_labels or []) if str(label).strip()]
    if labels:
        _set_legend_text(layer, [rf"\l({index}) {label}" for index, label in enumerate(labels, 1)])


def _style_legend(layer: Any) -> None:
    for command in [
        "legend.background=0;",
        "legend.whiteout=0;",
        "legend.keepInside=1;",
        "legend.x=layer.x.from+legend.dx/2; legend.y=layer.y.to-legend.dy/2;",
    ]:
        _lt_exec(layer, command)


def _set_legend_text(layer: Any, lines: list[str]) -> None:
    if not lines:
        return
    legend_text = "%(CRLF)".join(lines)
    _lt_exec(layer, f'legend.text$="{legend_text}";')
    _style_legend(layer)


def _legend_escape(label: Any) -> str:
    """Sanitize a curve label for use inside a LabTalk legend.text$ string."""
    text = str(label).strip()
    return "".join(ch for ch in text if ch not in '"%$;')


def _apply_origin_xanes_xlim(
    layer: Any,
    sheet: OriginSheet,
    frame: pd.DataFrame,
    x_column: str | None,
    y_columns: list[str] | None = None,
) -> None:
    if sheet.role not in {"xanes", "derivative"} or sheet.xanes_entry is None or x_column is None:
        return
    if "xanes_window_ev" not in sheet.xanes_entry:
        energy_values = pd.Series(pd.to_numeric(frame[x_column], errors="coerce")).dropna().tolist()
        if not energy_values:
            return
        xlim = calculate_xanes_xlim(
            energy_values,
            sheet.xanes_entry["element"],
            sheet.xanes_entry["edge"],
            e0=sheet.xanes_entry.get("e0"),
        )
        sheet.xanes_entry.update(xlim)
    x_from, x_to = sheet.xanes_entry["xanes_window_ev"]
    _lt_exec(layer, f"layer.x.from={float(x_from):.6g}; layer.x.to={float(x_to):.6g};")
    _rescale_y_to_window(
        layer,
        frame,
        x_column,
        y_columns or [],
        float(x_from),
        float(x_to),
        floor_zero=sheet.role in ZERO_FLOOR_ROLES,
    )


def _rescale_y_to_window(
    layer: Any,
    frame: pd.DataFrame,
    x_column: str,
    y_columns: list[str],
    x_from: float,
    x_to: float,
    floor_zero: bool = False,
) -> None:
    """Set y limits from the data inside the x window (5% margin)."""
    columns = [column for column in y_columns if column in frame.columns]
    if not columns or x_column not in frame.columns:
        return
    x_values = pd.Series(pd.to_numeric(frame[x_column], errors="coerce"))
    mask = (x_values >= x_from) & (x_values <= x_to)
    if not mask.any():
        return
    window = frame.loc[mask, columns].apply(pd.to_numeric, errors="coerce")
    y_min = window.min().min()
    y_max = window.max().max()
    if pd.isna(y_min) or pd.isna(y_max):
        return
    span = float(y_max) - float(y_min)
    margin = span * 0.05 if span > 0 else max(abs(float(y_max)), 1.0) * 0.05
    y_from = 0.0 if floor_zero else float(y_min) - margin
    _lt_exec(layer, f"layer.y.from={y_from:.6g}; layer.y.to={float(y_max) + margin:.6g};")


def _wt_cmap_name(plot_config: dict[str, Any]) -> str:
    """Return the matplotlib colormap the exported figures use for WT maps."""
    from matplotlib import colormaps

    name = str(plot_config.get("wt_cmap", DEFAULT_WT_CMAP) or DEFAULT_WT_CMAP).strip()
    return name if name in colormaps else DEFAULT_WT_CMAP


def _jasc_palette_text(cmap_name: str, colors: int = 256) -> str | None:
    """Render a matplotlib colormap as a JASC ASCII palette.

    Origin reads JASC ``.pal`` files from its palette folder, which is the only
    way to give an Origin contour the exact colours matplotlib used.
    """
    from matplotlib import colormaps

    try:
        cmap = colormaps[cmap_name]
    except KeyError:
        return None
    lines = ["JASC-PAL", "0100", str(colors)]
    for index in range(colors):
        red, green, blue, _alpha = cmap(index / (colors - 1))
        lines.append(f"{round(red * 255)} {round(green * 255)} {round(blue * 255)}")
    return "\r\n".join(lines) + "\r\n"


def _install_wavelet_palette(op: Any, plot_config: dict[str, Any], results: list[SampleResult]) -> str | None:
    """Install the configured colormap as an Origin palette and return its file name.

    Returns ``None`` when the palette cannot be written, in which case the
    caller falls back to an Origin built-in.  A failure here must never abort
    the export, so every step is best-effort and reported as a warning.
    """
    cmap_name = _wt_cmap_name(plot_config)
    text = _jasc_palette_text(cmap_name)
    if text is None:
        return None
    file_name = f"{WT_PALETTE_PREFIX}{cmap_name}.pal"
    try:
        palette_dir = Path(str(op.path("u"))) / "Palettes"
        palette_dir.mkdir(parents=True, exist_ok=True)
        palette_path = palette_dir / file_name
        if not palette_path.exists() or palette_path.read_text(encoding="ascii", errors="ignore") != text:
            palette_path.write_text(text, encoding="ascii", newline="")
    except Exception as exc:
        message = (
            f"Origin wavelet palette '{cmap_name}' could not be installed ({exc}); "
            f"falling back to Origin's {WT_PALETTE_FALLBACK} palette."
        )
        for result in results:
            result.warnings.append(message)
        return None
    return file_name


def _apply_wavelet_palette(graph: Any, layer: Any, plot: Any, palette: str | None) -> None:
    """Colour a WT contour with *palette*, falling back to an Origin built-in."""
    if palette:
        try:
            plot.colormap = palette
            return
        except Exception:
            pass
        # Older originpro builds expose the palette only through LabTalk, which
        # wants the palette name without its .pal extension.
        stem = palette[:-4] if palette.lower().endswith(".pal") else palette
        for target in (layer, graph):
            _lt_exec(target, f'layer.cmap.palette$="{stem}";')
        return
    for target in (layer, graph):
        _lt_exec(target, f'layer.cmap.palette$="{WT_PALETTE_FALLBACK}";')


def _wavelet_matrix(op: Any, sheet: OriginSheet) -> Any:
    """Avoid triangulating dense regular grids. No interpolation or resampling."""
    x, y = sheet.x_column, sheet.y_coordinate_column
    if not x or not y:
        return None
    frame = sheet.frame
    xs, ys = (np.unique(frame[col].to_numpy(dtype=float)) for col in (x, y))
    if min(len(xs), len(ys)) < 2 or len(xs) * len(ys) != len(frame):
        return None
    for axis in (xs, ys):
        if not np.isfinite(axis).all() or not np.allclose(np.diff(axis), axis[1] - axis[0], rtol=1e-7, atol=1e-12):
            return None
    if frame.duplicated([x, y]).any():
        return None
    ordered = frame.sort_values([y, x])
    values = np.stack([ordered[col].to_numpy(dtype=float).reshape(len(ys), len(xs)) for col in sheet.z_columns])
    matrix = op.new_sheet("m", lname=_origin_label(sheet.sample, "WT matrix", sheet.stem))
    matrix.from_np(values)
    matrix.xymap = (float(xs[0]), float(xs[-1]), float(ys[0]), float(ys[-1]))
    matrix.set_labels(sheet.z_columns)
    return matrix


def _add_wavelet_plot(layer: Any, source: Any, offset: int) -> Any:
    if hasattr(source, "from_np2d"):
        plot = layer.add_mplot(source, offset, type="contour")
        _rescale_layer(layer)
        return plot
    return layer.add_plot(source, coly=1, colx=0, colz=2 + offset, type=WT_CONTOUR_PLOT_TYPE)


def _plot_wavelet_sheet(op: Any, wks: Any, sheet: OriginSheet, origin_style: OriginStyle | None = None) -> None:
    """One contour graph per dataset via the originpro API (no X-Functions)."""
    resolved = origin_style or _origin_style(None)
    for offset, z_name in enumerate(sheet.z_columns):
        graph_name = _origin_label(sheet.sample, "WT", z_name)
        graph = None
        for template in ("Contour" if hasattr(wks, "from_np2d") else "TriContour", ""):
            try:
                graph = op.new_graph(lname=graph_name, template=template)
            except Exception:
                graph = None
            if graph is not None:
                break
        if graph is None:
            continue
        layer = graph[0]
        plot = None
        try:
            plot = _add_wavelet_plot(layer, wks, offset)
        except Exception:
            plot = None
        if plot is None:
            continue
        try:
            _style_wavelet_layer(graph, layer, resolved, z_name)
            _apply_wavelet_palette(graph, layer, plot, resolved.palette)
        except Exception:
            pass
        z_values = sheet.frame[z_name]
        if isinstance(z_values, pd.DataFrame):
            z_values = z_values.iloc[:, 0]
        _set_wavelet_levels(plot, z_values)
        _lt_exec(layer, "layer.cmap.showLines(3); layer.cmap.showLabels(3);")


def _style_wavelet_layer(
    graph: Any, layer: Any, origin_style: OriginStyle | None = None, tag: str = ""
) -> None:
    resolved = origin_style or _origin_style(None)
    k_from, k_to = resolved.wt_k_range
    r_from, r_to = resolved.wt_r_range
    for command in [
        f"layer.x.from={k_from:g}; layer.x.to={k_to:g};"
        f" layer.y.from={r_from:g}; layer.y.to={r_to:g};",
        f"layer.x.inc={style.K_TICK_STEP:g}; layer.y.inc={style.R_TICK_STEP:g};",
        "layer.x.grid=0; layer.y.grid=0; layer.x.mgrid=0; layer.y.mgrid=0;",
        "layer.x.opposite=1; layer.y.opposite=1;",
        f'label -xb "{style.k_axis_label("origin")}";',
        f'label -yl "{style.r_axis_label("origin")}";',
        "label -r legend;",
        "label -r cntrs;",
    ]:
        _lt_exec(layer, command)
    if tag:
        _lt_exec(layer, f'label -p 2 2 -s -n wttag "{_legend_escape(tag)}";')
        _lt_exec(layer, "wttag.background=0; wttag.keepInside=1; wttag.anchor=1;")
        _lt_exec(layer, "wttag.color=color(white);")
    for command in [
        f"layer.cmap.numcolors={WT_COLOR_LEVELS};",
        "layer.cmap.fill=1; layer.contour.lines=0;",
    ]:
        _lt_exec(layer, command)
        _lt_exec(graph, command)


def _set_wavelet_levels(plot: Any, values: pd.Series) -> None:
    levels = _wavelet_levels(values)
    if not levels:
        return
    try:
        plot.zlevels = {"minors": 0, "levels": levels}
    except Exception:
        pass


def _wavelet_levels(values: pd.Series) -> list[float]:
    """Colour levels matching ``plots._plot_wt_contour``.

    matplotlib fills the WT map with ``linspace(0, max, 30)``, so a wavelet
    modulus is coloured from zero rather than from its own minimum.  Origin has
    to use the same floor, otherwise identical data lands on different colours
    even when both sides use the same palette.
    """
    numeric = pd.Series(pd.to_numeric(values, errors="coerce")).dropna()
    if numeric.empty:
        return []
    z_max = float(numeric.max())
    z_min = min(0.0, float(numeric.min()))
    if z_min == z_max:
        return [z_min]
    step = (z_max - z_min) / (WT_COLOR_LEVELS - 1)
    levels = [z_min + step * index for index in range(WT_COLOR_LEVELS)]
    levels[0] = z_min
    levels[-1] = z_max
    return levels


def _lt_exec(obj: Any, command: str, raise_errors: bool = False) -> None:
    action = getattr(obj, "lt_exec", None)
    if not callable(action):
        if raise_errors:
            raise AttributeError("Object has no lt_exec method")
        return
    try:
        action(command)
    except Exception:
        if raise_errors:
            raise


def _color_for_column(column: str, index: int) -> str:
    return LINE_PALETTE[index % len(LINE_PALETTE)]


def _first_numeric_column(frame: pd.DataFrame) -> str | None:
    """Return the first column with at least two non-NaN numeric values."""
    numeric = frame.apply(pd.to_numeric, errors="coerce")
    for column in numeric.columns:
        if pd.Series(numeric[column]).notna().sum() >= 2:
            return str(column)
    return None


# Entire OLE objects (left, top, width, height in inches), including titles
# and ticks, for the report layout.
EKR_BOXES = [(0.935, 2.439, 3.811, 3.15), (4.746, 2.439, 3.876, 3.15), (8.556, 2.439, 3.860, 3.15)]
FIT_BOXES = [(2.09, 1.88, 4.44, 3.75), (6.80, 1.88, 4.43, 3.75)]
FIT_BOX_FULL = (2.09, 1.88, 9.14, 3.75)


def _wt_boxes(count: int) -> list[origin_panels.Box]:
    cols, width, height = (2, 4.096, 3.543) if count <= 4 else (4, 2.731, 2.362)
    return [(width * (i % cols), height * (i // cols), width, height) for i in range(count)]


def _panel_curves(sheet: OriginSheet, plotted: list[str] | None = None) -> list[tuple[np.ndarray, np.ndarray]]:
    if plotted is None:
        indices = _fit_plot_indices(sheet)
        if indices is None:
            return []
        x, *ys = (sheet.frame.iloc[:, index] for index in indices)
    else:
        if sheet.x_column is None:
            return []
        x = sheet.frame[sheet.x_column]
        ys = [sheet.frame[col] for col in plotted]
    xv = pd.to_numeric(x, errors="coerce").to_numpy(dtype=float)
    return [(xv, pd.to_numeric(y, errors="coerce").to_numpy(dtype=float)) for y in ys]


def _add_sheet_lines(layer: Any, wks: Any, sheet: OriginSheet) -> list[str]:
    """Plot every y column of a sheet as lines, coloured by column order."""
    _frame, _original, short_columns, column_map = _origin_frame(sheet.frame)
    x_index = _origin_column_index(_mapped_column(sheet.x_column, column_map), short_columns)
    plotted: list[str] = []
    plots = []
    for original in sheet.y_columns:
        y_index = _origin_column_index(_mapped_column(original, column_map), short_columns)
        if y_index is None:
            continue
        plot = layer.add_plot(wks, coly=y_index, colx=x_index if x_index is not None else 0, type="l")
        if plot is None:
            continue
        plots.append(plot)
        plotted.append(original)
    _group_line_plots(layer)
    for index, plot in enumerate(_layer_plots(layer, plots)[: len(plotted)]):
        _style_plot(plot, _color_for_column(plotted[index], index), line_width=1.1)
    return plotted


def _plot_merged_graphs(
    op: Any,
    written: list[tuple[Any, OriginSheet]],
    fit_registry: FitRegistry,
    origin_style: OriginStyle | None = None,
) -> list[origin_panels.PanelGraph]:
    """Merged panel figures: EKR side by side, all WT in a grid with
    sample labels, and EXAFS fits as k|R pairs per dataset."""
    pages = []
    resolved = origin_style or _origin_style(None)
    by_sample: dict[str, list[tuple[Any, OriginSheet]]] = {}
    for wks, sheet in written:
        by_sample.setdefault(sheet.sample, []).append((wks, sheet))

    # EKR: XANES | k-space | R-space magnitude, one merged graph per sample.
    for sample, entries in by_sample.items():
        panels = []
        for role in ("xanes", "k_space", "r_magnitude"):
            match = next((entry for entry in entries if entry[1].role == role), None)
            if match is not None:
                panels.append(match)
        if len(panels) < 2:
            continue
        page = origin_panels.make_graph(op, _origin_label(sample, "EKR merged"), EKR_BOXES[: len(panels)])
        pages.append(page)
        for layer, (wks, sheet) in zip(page.layers, panels):
            plotted = _add_sheet_lines(layer, wks, sheet)
            _style_line_layer(layer, sheet.x_label, sheet.y_axis_label, plotted)
            _rescale_layer(layer)
            x_range = resolved.x_range(_sheet_axis_kind(sheet))
            if x_range is not None:
                _lt_exec(layer, f"layer.x.from={x_range[0]:g}; layer.x.to={x_range[1]:g};")
            if sheet.role == "r_magnitude":
                _lt_exec(layer, "layer.y.from=0;")
            _apply_origin_xanes_xlim(
                layer, sheet, sheet.frame, sheet.x_column, sheet.y_columns
            )
            if sheet.role in ROLE_X_INC:
                _lt_exec(layer, f"layer.x.inc={ROLE_X_INC[sheet.role]:g};")
            origin_panels.line_layout(
                layer, _panel_curves(sheet, plotted), floor_zero=sheet.role in ZERO_FLOOR_ROLES,
                energy=sheet.role == "xanes",
            )

    # WT: one grid graph per sample group, sample name tagged per panel.
    wt_by_sample: dict[str, list[tuple[Any, OriginSheet, int, str]]] = {}
    for wks, sheet in written:
        if sheet.role != "wavelet":
            continue
        for offset, z_name in enumerate(sheet.z_columns):
            wt_by_sample.setdefault(sheet.sample, []).append((wks, sheet, offset, z_name))
    for sample, wt_panels in wt_by_sample.items():
        page = origin_panels.make_graph(
            op, _origin_label(sample, "WT merged"), _wt_boxes(len(wt_panels)), wavelet=True
        )
        pages.append(page)
        for layer, (source, sheet, offset, z_name) in zip(page.layers, wt_panels):
            plot = _add_wavelet_plot(layer, source, offset)
            if plot is None:
                raise OriginProjectError(f"Could not plot WT panel {sample}/{z_name}")
            _style_wavelet_layer(page.graph, layer, resolved, z_name)
            _set_wavelet_levels(plot, sheet.frame[z_name])
            _apply_wavelet_palette(page.graph, layer, plot, resolved.palette)
            _lt_exec(layer, "layer.cmap.showLines(3); layer.cmap.showLabels(3);")
            size = 8 if len(wt_panels) > 4 else 10
            origin_panels.axes(layer, size)
            _lt_exec(layer, f"wttag.fsize={size + 1}; wttag.color=color(white);")

    # EXAFS fits: keep k and R separate, with one header for each dataset.
    for (sample, stem), roles in fit_registry.items():
        has_k = "fit_k" in roles and _fit_plot_indices(roles["fit_k"][1]) is not None
        r_roles = [
            role
            for role in ("fit_rmag", "fit_rre")
            if role in roles and _fit_plot_indices(roles[role][1]) is not None
        ]
        if not has_k and not r_roles:
            # Neither side has plottable data (e.g. an Artemis export with
            # no usable k- or R-space columns); skip rather than emit a
            # slide-sized graph full of blank, unstyled placeholder layers.
            continue
        # A dataset missing its k- or R-space sibling (an Artemis session
        # that only exported one space for a given k weight) gets a single
        # full-width panel instead of a stray, un-plotted default layer.
        boxes = FIT_BOXES if has_k and r_roles else [FIT_BOX_FULL]
        page = origin_panels.make_graph(op, _origin_label(sample, "EXAFS fit merged", stem), boxes, caption=True)
        pages.append(page)
        layers = page.layers
        k_layer = layers[0] if has_k else None
        r_layer = layers[1] if has_k and r_roles else (layers[0] if r_roles else None)
        if has_k:
            wks, sheet = roles["fit_k"]
            _add_fit_pair(op, k_layer, wks, sheet, DATA_SYMBOL_CIRCLE, merged=True)
            _style_line_layer(
                k_layer,
                _axis_x_label("k"),
                _axis_y_label("k", sheet.k_weight),
                ["Data", "Fit"],
            )
            _rescale_layer(k_layer)
            _lt_exec(
                k_layer,
                f"layer.x.from={resolved.k_range[0]:g}; layer.x.to={resolved.k_range[1]:g};",
            )
            _lt_exec(k_layer, f"layer.x.inc={style.K_TICK_STEP:g};")
            origin_panels.line_layout(k_layer, _panel_curves(sheet), fit=True, caption=_legend_escape(stem))
        if r_roles:
            legend_lines: list[str] = []
            plot_index = 0
            for role in r_roles:
                wks, sheet = roles[role]
                symbol = DATA_SYMBOL_CIRCLE if role == "fit_rmag" else DATA_SYMBOL_SQUARE
                prefix = r"|\g(c)|" if role == "fit_rmag" else "Re"
                if _add_fit_pair(op, r_layer, wks, sheet, symbol, merged=True):
                    legend_lines.append(rf"\l({plot_index + 1}) {prefix} Data")
                    legend_lines.append(rf"\l({plot_index + 2}) {prefix} Fit")
                    plot_index += 2
            weight = roles[r_roles[0]][1].k_weight
            _style_line_layer(
                r_layer, _axis_x_label("r_mag"), _axis_y_label("r_mag", weight), None
            )
            _set_legend_text(r_layer, legend_lines)
            _rescale_layer(r_layer)
            _lt_exec(
                r_layer,
                f"layer.x.from={resolved.r_range[0]:g}; layer.x.to={resolved.r_range[1]:g};",
            )
            _lt_exec(r_layer, f"layer.x.inc={style.R_TICK_STEP:g};")
            curves = [curve for role in r_roles for curve in _panel_curves(roles[role][1])]
            origin_panels.line_layout(r_layer, curves, fit=True, caption="" if has_k else _legend_escape(stem))
    return pages


def _origin_label(*parts: str) -> str:
    text = "_".join(str(part).strip() for part in parts if str(part).strip())
    safe = "".join(ch if ch.isalnum() or ch in (" ", "_", "-") else "_" for ch in text)
    return safe[:120] or "XAFS"
