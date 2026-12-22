"""One numeric-table reader for every technique.

Replaces three separate parsers:

* ``xafs_software.readers.read_table``     — triple delimiter detection, comment
  headers, Artemis metadata (the most complete of the three; the basis here)
* ``topas_multiphase_core._load_numeric``  — minimum-column validation
* ``origin_total_scattering.read_dataset`` — extension dispatch, four-column
  ``.fgr`` contract

Design rules
------------
* Never silently drop a malformed row: a row with the wrong arity is an error
  naming the line, because a silently skipped row is a silently wrong figure.
* Column names come from the file when the file states them, never invented.
* The reader does no science.  It returns numbers and names; meaning is applied
  by the kind registry.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import numpy as np

from .errors import DataFormatError
from .kinds import DataKind, classify, content_answer, content_signals, spec_for

__all__ = [
    "NumericTable",
    "read_table",
    "read_typed",
    "DifferenceConvention",
    "fgr_difference_convention",
]

_COMMENT_PREFIXES = ("#", ";", "!", "'")


@dataclass(frozen=True, slots=True)
class NumericTable:
    """A parsed numeric table.

    Attributes:
        path: Source file.
        data: ``(n_rows, n_columns)`` float array.
        columns: Column names — from the file's own header when it had one,
            otherwise ``col0 … colN``.
        header_lines: Comment lines kept verbatim, for provenance and for
            beamline metadata that later modules parse.
        named_columns: True when ``columns`` came from the file rather than
            being generated.
        stopped_at_line: Line number where a non-numeric line ended the read,
            or ``None`` when the whole file was consumed.  See :attr:`warnings`.
        n_nonfinite: Count of NaN/±Inf values in :attr:`data`.
        notes: What an instrument-file reader had to say about the data.
    """

    path: Path
    data: np.ndarray
    columns: tuple[str, ...]
    header_lines: tuple[str, ...] = ()
    named_columns: bool = False
    stopped_at_line: int | None = None
    n_nonfinite: int = 0
    notes: tuple[str, ...] = ()

    @property
    def warnings(self) -> tuple[str, ...]:
        """Everything the read survived but the user still needs told.

        The reader used to stop at the first non-numeric line after the data
        and say nothing, so a two-block export or a file with a footer plotted
        as a curve that simply ended early — perfectly plausible-looking and
        wrong.  ``float("nan")`` and ``float("inf")`` likewise parse, and a NaN
        run in a G(r) is a gap in the measurement, not a value.  Neither is
        made fatal here (both occur in real exports); both are reported.
        """
        notes: list[str] = list(self.notes)
        if self.stopped_at_line is not None:
            notes.append(
                f"Line {self.stopped_at_line} contains nonnumeric data. "
                f"Read {self.n_rows} rows. Check for additional data blocks."
            )
        if self.n_nonfinite:
            notes.append(f"Found {self.n_nonfinite} NaN or infinite values. Plots may contain gaps.")
        return tuple(notes)

    @property
    def n_rows(self) -> int:
        return int(self.data.shape[0])

    @property
    def n_columns(self) -> int:
        return int(self.data.shape[1])

    def column(self, name_or_index: str | int) -> np.ndarray:
        """One column by name or position."""
        if isinstance(name_or_index, int):
            return self.data[:, name_or_index]
        try:
            index = self.columns.index(name_or_index)
        except ValueError:
            raise KeyError(
                f"{self.path.name} has no column {name_or_index!r}; "
                f"available: {', '.join(self.columns)}"
            ) from None
        return self.data[:, index]

    def xy(self, x: int = 0, y: int = 1) -> tuple[np.ndarray, np.ndarray]:
        return self.data[:, x], self.data[:, y]


def _split(line: str) -> list[str]:
    """Split one data line, detecting the delimiter per line.

    Tab and comma are only honoured when they actually appear; otherwise any
    run of whitespace separates.  Detecting per line rather than per file makes
    the reader tolerant of the mixed exports Athena and TOPAS both produce.
    """
    if "\t" in line:
        parts = [part.strip() for part in line.split("\t")]
    elif "," in line:
        parts = [part.strip() for part in line.split(",")]
    else:
        parts = line.split()
    return [part for part in parts if part != ""]


def _is_numeric(token: str) -> bool:
    try:
        float(token)
    except ValueError:
        return False
    return True


def read_table(
    path: Path | str,
    *,
    min_columns: int = 2,
    exact_columns: int | None = None,
    encoding: str = "utf-8",
) -> NumericTable:
    """Read a whitespace/tab/comma-separated numeric table.

    Args:
        path: File to read.
        min_columns: Reject the file if fewer numeric columns are present.
        exact_columns: Reject the file unless exactly this many are present
            (the ``.fgr`` four-column contract).

    Raises:
        DataFormatError: unreadable file, no numeric rows, wrong column count,
            or a row whose arity differs from the rest of the table.
    """
    path = Path(path)
    try:
        text = path.read_text(encoding=encoding, errors="replace")
    except OSError as exc:
        raise DataFormatError(f"Cannot read file: {exc}", path=path) from exc

    header_lines: list[str] = []
    pending_header: list[str] | None = None
    rows: list[list[float]] = []
    width: int | None = None
    first_data_line: int | None = None
    stopped_at_line: int | None = None

    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith(_COMMENT_PREFIXES):
            header_lines.append(raw.rstrip())
            stripped = line.lstrip("".join(_COMMENT_PREFIXES)).strip()
            tokens = _split(stripped)
            if tokens and not any(_is_numeric(token) for token in tokens):
                pending_header = tokens
            continue

        tokens = _split(line)
        if not tokens:
            continue

        if not all(_is_numeric(token) for token in tokens):
            if rows:
                # Trailing junk after real data — stop rather than guess, but
                # record where, so the caller can say so instead of shipping a
                # curve that quietly ends early.
                stopped_at_line = number
                break
            # A bare header line such as ``r Gcalc Gobs Gdiff``.
            pending_header = tokens
            header_lines.append(raw.rstrip())
            continue

        values = [float(token) for token in tokens]
        if width is None:
            width = len(values)
            first_data_line = number
        elif len(values) != width:
            raise DataFormatError(
                f"Step {number} row contains {len(values)} Column, "
                f"starting at row {first_data_line} the file has {width} Column",
                path=path,
                line_number=number,
                expected=f"Per line {width} numbers",
            )
        rows.append(values)

    if not rows or width is None:
        raise DataFormatError(
            "No numeric rows found",
            path=path,
            expected="Separate numeric columns by spaces, tabs or commas. "
                     "Blank lines and lines beginning with # ; ! ' are ignored",
        )

    if exact_columns is not None and width != exact_columns:
        raise DataFormatError(
            f"File has {width} Column, this type requires exactly {exact_columns} Column",
            path=path,
            expected=f"{exact_columns} Column",
        )
    if width < min_columns:
        raise DataFormatError(
            f"File only has {width} Column, fewer than required {min_columns} Column",
            path=path,
            expected=f"at least {min_columns} Column",
        )

    if pending_header and len(pending_header) == width:
        columns = tuple(pending_header)
        named = True
    else:
        columns = tuple(f"col{index}" for index in range(width))
        named = False

    array = np.asarray(rows, dtype=float)
    return NumericTable(
        path=path,
        data=array,
        columns=columns,
        header_lines=tuple(header_lines),
        named_columns=named,
        stopped_at_line=stopped_at_line,
        n_nonfinite=int(np.count_nonzero(~np.isfinite(array))),
    )


def _first_curve_table(path: Path) -> NumericTable:
    signals = content_signals(path)
    first = signals[0]
    notes = [str(note) for note in first.metadata.get("warnings", ())]
    if len(signals) > 1:
        notes.append(f"The file holds {len(signals)} curves; only the first one is used here.")
    data = np.column_stack([first.x, first.data]).astype(float)
    return NumericTable(
        path=path,
        data=data,
        columns=(first.axes[0].name, first.quantity or "y"),
        n_nonfinite=int(np.count_nonzero(~np.isfinite(data))),
        notes=tuple(notes),
    )


def read_typed(path: Path | str) -> tuple[DataKind, NumericTable]:
    """Classify a file, then read it under that kind's column contract.

    Classification is :func:`~xbench_core.kinds.classify`, the same as
    :func:`scan` uses.  An instrument file that only a content reader
    understands comes back as the x and y of its first curve, with a note in
    :attr:`NumericTable.warnings` when it holds more.

    Raises:
        DataFormatError: the file is not a recognised data kind, or violates
            its kind's column contract.
    """
    path = Path(path)
    answer = content_answer(path)
    kind = classify(path, answer)
    if kind is None:
        raise DataFormatError(
            "Unrecognized data type",
            path=path,
            expected="Registered extensions, See xbench_core.kinds",
        )
    spec = spec_for(kind)
    if answer is not None and answer.status == "ok" and not answer.plain_table:
        return kind, _first_curve_table(path)
    table = read_table(
        path,
        min_columns=spec.min_columns,
        exact_columns=spec.exact_columns,
    )
    if not table.named_columns and spec.column_names:
        # Fill in the contract's names when the file itself stated none.
        names = spec.column_names[: table.n_columns]
        if len(names) == table.n_columns:
            table = NumericTable(
                path=table.path,
                data=table.data,
                columns=tuple(names),
                header_lines=table.header_lines,
                named_columns=False,
                stopped_at_line=table.stopped_at_line,
                n_nonfinite=table.n_nonfinite,
            )
    return kind, table


class DifferenceConvention(StrEnum):
    """Which way round a fit's difference curve was computed."""

    OBS_MINUS_CALC = "obs_minus_calc"
    CALC_MINUS_OBS = "calc_minus_obs"
    UNKNOWN = "unknown"


def fgr_difference_convention(
    table: NumericTable, *, tolerance: float = 1e-5
) -> tuple[DifferenceConvention, float]:
    """Determine the sign convention of a PDFgui ``.fgr`` difference column.

    The four-column header ``r Gcalc Gobs Gdiff`` fixes the column *order* but
    not the *sign* of the difference, and the two are not interchangeable: on
    the group's own ``FePtO-260-qmax20_x-ray_pdf_fit.fgr`` the residual is
    ``Gcalc − Gobs`` plus a constant display offset, so anyone recomputing
    ``Gobs − Gcalc`` gets a curve mirrored about the offset line.

    Rather than hard-code either convention, measure it: the correct one leaves
    ``Gdiff − residual`` exactly constant.

    Returns:
        The convention that holds, and the constant display offset that was
        added to push the difference curve below the data.  ``UNKNOWN`` with
        offset ``nan`` when neither is constant — which means the file is not
        a plain residual and must not be replotted as one.
    """
    try:
        r_index = [c.lower() for c in table.columns].index("r")
        calc = table.column(table.columns[r_index + 1])
        obs = table.column(table.columns[r_index + 2])
        diff = table.column(table.columns[r_index + 3])
    except (ValueError, IndexError) as exc:
        raise DataFormatError(
            "Expected four columns r/Gcalc/Gobs/Gdiff structure, Cannot determine the difference sign convention",
            path=table.path,
            expected="r Gcalc Gobs Gdiff",
        ) from exc

    # The two conventions differ by twice the residual, which is orders of
    # magnitude larger than the rounding in a six-decimal export, so the scale
    # can safely follow the written magnitudes without blurring them together.
    scale = max(
        float(np.max(np.abs(diff))),
        float(np.max(np.abs(obs - calc))),
        1.0,
    )
    for convention, residual in (
        (DifferenceConvention.OBS_MINUS_CALC, obs - calc),
        (DifferenceConvention.CALC_MINUS_OBS, calc - obs),
    ):
        offsets = diff - residual
        spread = float(np.max(offsets) - np.min(offsets))
        if spread <= tolerance * scale:
            return convention, float(np.mean(offsets))

    return DifferenceConvention.UNKNOWN, float("nan")
