"""Extract lightweight scientific metrics from discovered XAFS sample data.

This module operates on :class:`~xafs_software.models.SampleFiles` objects
and produces :class:`~xafs_software.models.SampleResult` instances that
carry E0, k-peak, R-peak, and fitting-table metrics.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .models import Metric, SampleFiles, SampleResult
from .readers import numeric_xy_series, read_table
from .utils import find_column
from .lcf import add_lcf_metrics


ROLE_COLUMNS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "xanes": (("energy",), ()),
    "derivative": (("energy",), ()),
    "k_space": (("k",), ("energy",)),
    "r_magnitude": (("r",), ()),
    "r_real": (("r",), ()),
}


def analyze_sample(sample: SampleFiles, lcf_config: dict | None = None) -> SampleResult:
    result = SampleResult(sample=sample)
    _add_file_metrics(result)
    _add_xanes_metrics(result)
    _add_curve_peak(result, "k_space", "k_peak", "1/A")
    _add_curve_peak(result, "r_magnitude", "r_peak", "A")
    _add_fit_table_metrics(result)
    add_lcf_metrics(result, lcf_config)
    _add_completeness_warnings(result)
    return result


def _add_file_metrics(result: SampleResult) -> None:
    for role, files in sorted(result.sample.files.items()):
        result.metrics.append(Metric(f"{role}_files", len(files)))


def _add_xanes_metrics(result: SampleResult) -> None:
    derivative = result.sample.first("derivative")
    xanes = result.sample.first("xanes")
    try:
        if derivative is not None:
            xy = _role_xy(read_table(derivative), "derivative")
            if xy is not None:
                x, y = xy
                result.metrics.append(Metric("estimated_e0", float(x.iloc[int(np.nanargmax(y))]), "eV"))
                return
        if xanes is not None:
            xy = _role_xy(read_table(xanes), "xanes")
            if xy is not None:
                x, y = xy
                gradient = np.gradient(y.to_numpy(dtype=float), x.to_numpy(dtype=float))
                result.metrics.append(Metric("estimated_e0", float(x.iloc[int(np.nanargmax(gradient))]), "eV"))
    except Exception as exc:
        result.warnings.append(f"XANES metric skipped: {exc}")


def _add_curve_peak(result: SampleResult, role: str, metric_name: str, unit: str) -> None:
    path = result.sample.first(role)
    if path is None:
        return
    try:
        xy = _role_xy(read_table(path), role)
        if xy is None:
            result.warnings.append(f"{role} file has fewer than two numeric columns: {path.name}")
            return
        x, y = xy
        index = int(np.nanargmax(np.abs(y.to_numpy(dtype=float))))
        result.metrics.append(Metric(metric_name, float(x.iloc[index]), unit))
    except Exception as exc:
        result.warnings.append(f"{role} metric skipped: {exc}")


def _role_xy(frame: pd.DataFrame, role: str) -> tuple[pd.Series, pd.Series] | None:
    x_columns, skip_y_columns = ROLE_COLUMNS.get(role, ((), ()))
    series = numeric_xy_series(frame, x_columns=x_columns, skip_y_columns=skip_y_columns)
    if not series:
        return None
    _label, x, y = series[-1]
    return x, y


def _add_fit_table_metrics(result: SampleResult) -> None:
    path = result.sample.first("fit_table")
    if path is None:
        return
    try:
        table = read_table(path)
        result.metrics.append(Metric("fit_rows", len(table)))
        r_factor_col = find_column(table, ("r factor", "rfactor", "r-factor"))
        if r_factor_col is not None:
            values = pd.to_numeric(table[r_factor_col], errors="coerce").dropna()
            if not values.empty:
                result.metrics.append(Metric("fit_r_factor_min", float(values.min())))
                result.metrics.append(Metric("fit_r_factor_max", float(values.max())))
    except Exception as exc:
        result.warnings.append(f"fit table skipped: {exc}")





def _add_completeness_warnings(result: SampleResult) -> None:
    if any(role in result.sample.files for role in ("lcf", "lcf_sequence")):
        return
    expected = ("xanes", "k_space", "r_magnitude", "fit_table")
    for role in expected:
        if role not in result.sample.files:
            result.warnings.append(f"missing {role} data")
