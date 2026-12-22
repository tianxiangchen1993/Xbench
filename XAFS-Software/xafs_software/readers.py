"""Read whitespace-delimited and CSV scientific tables.

The :func:`read_table` reader tries multiple delimiters and picks the parse
that yields the most columns, making it robust against the inconsistent
formats produced by Athena, Artemis, and synchrotron beamline software.
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

import pandas as pd


def read_table(path: str | Path) -> pd.DataFrame:
    """Read a scientific table, with or without its original header block.

    Athena/Artemis exports carry their column names in leading ``#`` comment
    lines.  Users routinely strip that block before handing the file to other
    software, which leaves a file whose very first line is already data.  Such
    a file must not be parsed with pandas' default ``header=0``: that would
    consume the first data row and turn the column labels into numbers.  A
    header-less file is therefore read with ``header=None`` and given the
    column names its header would have carried, so that a stripped file and an
    un-stripped file produce the same frame.
    """
    source = Path(path)
    comment_columns = _comment_columns(source)
    numeric_first_row = _first_data_row_is_numeric(source)
    attempts = (
        {"sep": r"\s+", "engine": "python", "comment": "#"},
        {"sep": ",", "engine": "python", "comment": "#"},
        # Tab-separated tables hide behind .csv names (the EXAFS fitting
        # summary is one): sample names contain spaces and rows can carry a
        # stray empty field ("...\t \t1.5-3.5"), which a whitespace parse
        # shifts into the wrong columns.  \s*\t\s* collapses that stray
        # field; on non-tab files this attempt yields one column and is
        # discarded by the shape check below.
        {"sep": r"\s*\t\s*", "engine": "python", "comment": "#"},
        {"sep": None, "engine": "python", "comment": "#"},
    )
    last_error: Exception | None = None
    candidates: list[pd.DataFrame] = []
    for options in attempts:
        try:
            frame = _read_csv_with_optional_comment_header(source, options, comment_columns, numeric_first_row)
            frame = _drop_empty_columns(frame)
            if frame.shape[1] >= 2:
                candidates.append(frame)
        except Exception as exc:
            last_error = exc
    # Prefer the cleanest parse, not merely the widest one: pandas' delimiter
    # sniffer splits whitespace-aligned columns on every single space, which
    # yields many extra columns riddled with gaps.  Ranking by gap fraction
    # first and column count second keeps the correctly delimited parse.
    best_frame = max(candidates, key=lambda frame: (-_missing_fraction(frame), frame.shape[1]), default=None)
    if best_frame is not None:
        best_frame.columns = _clean_column_names(best_frame.columns)
        return best_frame
    if last_error is not None:
        raise ValueError(f"Could not read table {source}: {last_error}") from last_error
    raise ValueError(f"Could not read table {source}")


def read_fitting_table(path: str | Path) -> pd.DataFrame:
    """Read an Artemis EXAFS fitting table with ``# Column.N:`` headers."""
    return read_table(path)


def read_artemis_metadata(path: str | Path) -> dict[str, str]:
    """Return key-value metadata from leading Artemis/XDI comment lines."""
    metadata: dict[str, str] = {}
    try:
        with Path(path).open("r", encoding="utf-8", errors="ignore") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line:
                    continue
                if not line.startswith("#"):
                    break
                value = line.lstrip("#").strip()
                if ":" not in value:
                    continue
                key, raw_value = value.split(":", 1)
                key = key.strip()
                raw_value = raw_value.strip()
                if key and raw_value:
                    metadata[key] = raw_value
    except OSError:
        return metadata
    return metadata


def numeric_xy(frame: pd.DataFrame, start_column: int = 0) -> tuple[pd.Series, pd.Series] | None:
    numeric = frame.apply(pd.to_numeric, errors="coerce")
    usable = [col for col in numeric.columns[start_column:] if numeric[col].notna().sum() >= 2]
    if len(usable) < 2:
        return None
    x = numeric[usable[0]]
    y = numeric[usable[1]]
    valid = x.notna() & y.notna()
    if valid.sum() < 2:
        return None
    return x[valid], y[valid]


def numeric_xy_series(
    frame: pd.DataFrame,
    x_columns: tuple[str, ...] = (),
    skip_y_columns: tuple[str, ...] = (),
) -> list[tuple[str, pd.Series, pd.Series]]:
    numeric = frame.apply(pd.to_numeric, errors="coerce")
    usable = [col for col in numeric.columns if numeric[col].notna().sum() >= 2]
    if len(usable) < 2:
        return []

    x_column = _find_named_column(usable, x_columns) or usable[0]
    skipped = {_normalize_column_name(name) for name in skip_y_columns}
    skipped.add(_normalize_column_name(str(x_column)))

    y_columns = [col for col in usable if _normalize_column_name(str(col)) not in skipped]
    if not y_columns:
        y_columns = [col for col in usable if col != x_column]

    x = numeric[x_column]
    series = []
    for y_column in y_columns:
        y = numeric[y_column]
        valid = x.notna() & y.notna()
        if valid.sum() >= 2:
            series.append((str(y_column), x[valid], y[valid]))
    return series


def _missing_fraction(frame: pd.DataFrame) -> float:
    """Fraction of cells in *frame* that are empty."""
    total = frame.shape[0] * frame.shape[1]
    if total == 0:
        return 1.0
    return float(frame.isna().to_numpy().sum()) / float(total)


def _drop_empty_columns(frame: pd.DataFrame) -> pd.DataFrame:
    unnamed = [col for col in frame.columns if str(col).startswith("Unnamed:")]
    frame = frame.drop(columns=unnamed, errors="ignore")
    frame = frame.dropna(axis=0, how="all")
    return frame.dropna(axis=1, how="all")


def _read_csv_with_optional_comment_header(
    source: Path,
    options: dict[str, object],
    comment_columns: list[str] | None,
    numeric_first_row: bool = False,
) -> pd.DataFrame:
    if comment_columns:
        try:
            frame = pd.read_csv(source, header=None, names=comment_columns, **options)
            frame = _drop_empty_columns(frame)
            if frame.shape[1] == len(comment_columns):
                return frame
        except Exception:
            pass
    if numeric_first_row:
        frame = _drop_empty_columns(pd.read_csv(source, header=None, **options))
        frame.columns = _convention_column_names(source, frame)
        return frame
    return pd.read_csv(source, **options)


# Athena/Artemis name their first column by export type.  A file whose header
# block has been stripped no longer says so, but the convention is fixed, so
# the leading axis can be restored from the extension alone.
ATHENA_X_COLUMNS: dict[str, str] = {
    ".nor": "energy",
    ".nder": "energy",
    ".der": "energy",
    ".xmu": "energy",
    ".chi": "k",
    ".chik": "k",
    ".chik1": "k",
    ".chik2": "k",
    ".chik3": "k",
    ".k1": "k",
    ".k2": "k",
    ".k3": "k",
    ".chir_mag": "r",
    ".chir_re": "r",
    ".chir_im": "r",
    ".rmag": "r",
    ".rre": "r",
}


def _first_data_row_is_numeric(source: Path) -> bool:
    """True when the first non-comment line of *source* is already data.

    Such a file has no header row to consume, so it must be parsed with
    ``header=None``.
    """
    try:
        with source.open("r", encoding="utf-8", errors="ignore") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                values = [item for item in line.replace(",", " ").split() if item]
                return len(values) >= 2 and all(_looks_numeric(item) for item in values)
    except OSError:
        return False
    return False


def _convention_column_names(source: Path, frame: pd.DataFrame) -> list[str]:
    """Name the columns of a header-less frame the way its header would have.

    The x axis comes from the file extension.  A k- or R-space export whose
    second column is a monotonically rising eV axis is Athena's ``energy``
    companion column; naming it lets the rest of the pipeline exclude it from
    the plotted curves exactly as it does for a file that kept its header.
    Everything else falls back to positional ``colN`` names.
    """
    x_name = ATHENA_X_COLUMNS.get(source.suffix.lower())
    names: list[str] = []
    for position in range(frame.shape[1]):
        if position == 0 and x_name:
            names.append(x_name)
        elif (
            position == 1
            and x_name is not None
            and x_name != "energy"
            and _looks_like_energy_axis(frame.iloc[:, position])
        ):
            names.append("energy")
        else:
            names.append(f"col{position + 1}")
    return names


def _looks_like_energy_axis(series: pd.Series) -> bool:
    """True when *series* looks like an X-ray energy axis in eV."""
    values = pd.to_numeric(series, errors="coerce").dropna()
    if len(values) < 3:
        return False
    if values.min() < 1000 or values.max() > 200000:
        return False
    if values.max() - values.min() < 50:
        return False
    return bool((values.diff().dropna() > 0).all())


def _clean_column_names(columns: Any) -> list[str]:
    """Strip whitespace and stray quotes left over from a stripped header.

    Athena writes its column summary line as ``#  "k energy ...``; once the
    ``#`` is removed the leading quote becomes part of the first column name,
    so ``k`` would no longer be recognised as the x axis.  A cleaned name is
    only accepted when it does not collide with another column.
    """
    original = [str(column) for column in columns]
    cleaned: list[str] = []
    for name in original:
        candidate = name.strip().strip('"').strip("'").strip()
        cleaned.append(candidate or name)
    if len(set(cleaned)) != len(cleaned):
        seen: set[str] = set()
        result: list[str] = []
        for name, candidate in zip(original, cleaned):
            chosen = candidate if candidate not in seen else name
            seen.add(chosen)
            result.append(chosen)
        return result
    return cleaned


def _comment_columns(source: Path) -> list[str] | None:
    candidates: list[list[str]] = []
    artemis_columns: dict[int, str] = {}
    try:
        with source.open("r", encoding="utf-8", errors="ignore") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line:
                    continue
                if not line.startswith("#"):
                    break
                comment = line.lstrip("#").strip()
                column_match = re.match(r"Column\.(\d+):\s*(.*)", comment)
                if column_match:
                    index = int(column_match.group(1))
                    artemis_columns[index] = _artemis_column_name(column_match.group(2), index)
                    continue
                values = _split_comment_columns(comment)
                if values:
                    candidates.append(values)
    except OSError:
        return None
    if artemis_columns:
        return [name for _index, name in sorted(artemis_columns.items())]
    return candidates[-1] if candidates else None


def _artemis_column_name(raw: str, index: int) -> str:
    name = raw.strip().split()[0] if raw.strip() else ""
    return name or f"col{index}"


def _split_comment_columns(value: str) -> list[str] | None:
    if not value or ":" in value:
        return None
    normalized = value.replace(",", " ").replace("\t", " ")
    columns = [item.strip() for item in normalized.split() if item.strip()]
    if len(columns) < 2:
        return None
    if all(_looks_numeric(item) for item in columns):
        return None
    return columns


def _looks_numeric(value: str) -> bool:
    try:
        float(value)
        return True
    except ValueError:
        return False


def _find_named_column(columns: list[object], names: tuple[str, ...]) -> object | None:
    """Return the first item in *columns* matching any of *names* (normalised)."""
    wanted = {_normalize_column_name(name) for name in names}
    for column in columns:
        if _normalize_column_name(str(column)) in wanted:
            return column
    return None


def _normalize_column_name(value: str) -> str:
    return value.strip().lower().replace("_", "").replace("-", "").replace(" ", "")
