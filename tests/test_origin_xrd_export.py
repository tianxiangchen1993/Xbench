"""Tests for OriginPro XRD / TOPAS project export."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from xbench_origin.errors import OriginSessionError
from xbench_origin.session import OriginSession
from xbench_origin.style import Role
from xbench_origin.xrd_project import (
    OriginXrdCurve,
    OriginXrdExportRequest,
    OriginXrdHklTick,
    OriginXrdItem,
    export_xrd_project,
)


class FakeSheet:
    def __init__(self) -> None:
        self.lname = ""
        self.columns: list[tuple[int, list[float], str, str, str, str]] = []

    def from_list(
        self,
        column: int,
        values: list[float],
        label: str,
        units: str = "",
        comments: str = "",
        axis: str = "",
    ) -> None:
        self.columns.append((column, values, label, units, comments, axis))


class FakeBook:
    def __init__(self, name: str) -> None:
        self.lname = name
        self.sheets = [FakeSheet()]

    def __getitem__(self, index: int) -> FakeSheet:
        return self.sheets[index]

    def add_sheet(self) -> FakeSheet:
        sheet = FakeSheet()
        self.sheets.append(sheet)
        return sheet


class FakeAxis:
    def __init__(self) -> None:
        self.title = ""


class FakePlot:
    def __init__(self) -> None:
        self.color = ""
        self.symbol_interior = 0
        self.symbol_size = 0.0
        self.commands: list[str] = []
        self.floats: dict[str, float] = {}

    def set_float(self, name: str, value: float) -> None:
        self.floats[name] = value

    def set_cmd(self, command: str) -> None:
        self.commands.append(command)


class FakeLayer:
    def __init__(self) -> None:
        self.axes = {"x": FakeAxis(), "y": FakeAxis()}
        self.plots: list[tuple[FakeSheet, int, int, str, FakePlot]] = []
        self.rescaled = False

    def axis(self, name: str) -> FakeAxis:
        return self.axes[name]

    def add_plot(self, sheet: FakeSheet, y: int, x: int, *, type: str) -> FakePlot:
        plot = FakePlot()
        self.plots.append((sheet, y, x, type, plot))
        return plot

    def rescale(self) -> None:
        self.rescaled = True

    def lt_exec(self, _command: str) -> None:
        return


class FakeGraph:
    def __init__(self, name: str) -> None:
        self.lname = name
        self.layer = FakeLayer()

    def __getitem__(self, _index: int) -> FakeLayer:
        return self.layer


class FakeXrdOrigin:
    def __init__(self) -> None:
        self.po = object()
        self.books: list[FakeBook] = []
        self.graphs: list[FakeGraph] = []
        self.saved_paths: list[Path] = []

    def set_show(self, _visible: bool) -> None:
        return

    def new(self) -> None:
        return

    def pages(self, _kind: str):
        return iter(())

    def new_book(self, _kind: str, *, lname: str) -> FakeBook:
        book = FakeBook(lname)
        self.books.append(book)
        return book

    def new_graph(self, *, lname: str, template: str) -> FakeGraph:
        assert template == "line"
        graph = FakeGraph(lname)
        self.graphs.append(graph)
        return graph

    def save(self, path: str) -> bool:
        self.saved_paths.append(Path(path))
        Path(path).write_bytes(b"OPJU-XRD")
        return True

    def open(self, _path: str, readonly: bool = True, asksave: bool = False) -> bool:
        return readonly and not asksave

    def detach(self) -> None:
        return

    def exit(self) -> None:
        return


def test_empty_xrd_request_raises(tmp_path):
    backend = FakeXrdOrigin()
    session = OriginSession(backend, adopt_existing=True)
    req = OriginXrdExportRequest((), tmp_path / "empty.opju")
    with pytest.raises(OriginSessionError, match="Origin Export requires at least one XRD Project"):
        export_xrd_project(session, req)


def test_single_xrd_pattern_export(tmp_path):
    backend = FakeXrdOrigin()
    session = OriginSession(backend, adopt_existing=True)

    two_theta = np.array([10.0, 20.0, 30.0, 40.0])
    intensity = np.array([50.0, 150.0, 500.0, 80.0])
    item = OriginXrdItem(
        title="Li100_scan1",
        sample_id="Li100",
        curves=(OriginXrdCurve("Li100_scan1", two_theta, intensity, Role.SERIES),),
        axis_kind="2theta",
    )
    req = OriginXrdExportRequest((item,), tmp_path / "xrd_single.opju")
    result = export_xrd_project(session, req)

    assert result == tmp_path / "xrd_single.opju"
    assert result.read_bytes() == b"OPJU-XRD"
    assert len(backend.books) == 1
    assert len(backend.graphs) == 1

    sheet = backend.books[0].sheets[0]
    assert len(sheet.columns) == 2
    assert sheet.columns[0][2] == "X"
    assert sheet.columns[1][2] == "Li100_scan1"

    layer = backend.graphs[0].layer
    assert layer.rescaled
    assert "2θ" in layer.axes["x"].title
    assert "Intensity" in layer.axes["y"].title
    assert len(layer.plots) == 1
    assert layer.plots[0][3] == "l"


def test_rietveld_profile_with_multiphase_hkl_ticks(tmp_path):
    backend = FakeXrdOrigin()
    session = OriginSession(backend, adopt_existing=True)

    tt = np.linspace(10.0, 80.0, 100)
    yobs = 100.0 + 50.0 * np.sin(tt / 10.0)
    ycalc = yobs - 2.0
    ydiff = yobs - ycalc - 50.0

    ticks1 = np.array([18.5, 37.2, 44.1])
    ticks2 = np.array([18.7, 36.8, 65.0])

    item = OriginXrdItem(
        title="Li100_Rietveld",
        sample_id="Li100",
        curves=(
            OriginXrdCurve("Yobs", tt, yobs, Role.OBSERVED),
            OriginXrdCurve("Ycalc", tt, ycalc, Role.CALCULATED),
            OriginXrdCurve("Ydiff", tt, ydiff, Role.DIFFERENCE),
        ),
        ticks=(
            OriginXrdHklTick("Li2MnO3", 0, ticks1),
            OriginXrdHklTick("NCM111", 1, ticks2),
        ),
        axis_kind="2theta",
    )

    req = OriginXrdExportRequest((item,), tmp_path / "rietveld.opju")
    result = export_xrd_project(session, req)

    assert result.exists()
    sheet = backend.books[0].sheets[0]
    # 3 curves * 2 cols = 6 cols + 2 tick phases * 2 cols = 10 cols total
    assert len(sheet.columns) == 10
    col_labels = [c[2] for c in sheet.columns]
    assert "Yobs" in col_labels
    assert "Ycalc" in col_labels
    assert "Ydiff" in col_labels
    assert "Li2MnO3_tick" in col_labels
    assert "NCM111_tick" in col_labels

    # Check tick vertical segments separated by NaNs
    tick_x = sheet.columns[6][1]
    assert np.isnan(tick_x[2])  # pos1, pos1, NaN
    assert np.isnan(tick_x[5])  # pos2, pos2, NaN

    layer = backend.graphs[0].layer
    # 3 curves + 2 tick lines = 5 plots
    assert len(layer.plots) == 5
    # Yobs is scatter/symbols
    assert layer.plots[0][3] == "s"
    assert layer.plots[0][4].symbol_interior == 2
    # Ycalc and Ydiff are lines
    assert layer.plots[1][3] == "l"
    assert layer.plots[2][3] == "l"
    # Ticks are lines
    assert layer.plots[3][3] == "l"
    assert layer.plots[4][3] == "l"


def test_d_spacing_axis_labels_and_atomic_numbering(tmp_path):
    backend = FakeXrdOrigin()
    session = OriginSession(backend, adopt_existing=True)

    d_vals = np.array([1.0, 2.0, 3.0])
    item = OriginXrdItem(
        title="ND_pattern",
        sample_id="ND_sample",
        curves=(OriginXrdCurve("ND_data", d_vals, d_vals * 10, Role.SERIES),),
        axis_kind="d-spacing",
    )

    out = tmp_path / "nd.opju"
    out.write_bytes(b"EXISTING")
    req = OriginXrdExportRequest((item,), out)
    saved = export_xrd_project(session, req)

    # Must not overwrite existing file
    assert saved != out
    assert saved.name == "nd_1.opju"
    assert out.read_bytes() == b"EXISTING"
    assert saved.read_bytes() == b"OPJU-XRD"

    layer = backend.graphs[0].layer
    assert "d (Å)" in layer.axes["x"].title
