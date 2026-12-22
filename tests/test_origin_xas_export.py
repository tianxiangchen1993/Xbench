"""Tests for OriginPro XAS project export."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from xbench_core.kinds import DataKind
from xbench_origin.errors import OriginSessionError
from xbench_origin.session import OriginSession
from xbench_origin.style import Role
from xbench_origin.xas_project import (
    OriginXasCurve,
    OriginXasExportRequest,
    OriginXasItem,
    export_xas_project,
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


class FakeXasOrigin:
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
        Path(path).write_bytes(b"OPJU-XAS")
        return True

    def open(self, _path: str, readonly: bool = True, asksave: bool = False) -> bool:
        return readonly and not asksave

    def detach(self) -> None:
        return

    def exit(self) -> None:
        return


def test_empty_xas_request_raises(tmp_path):
    backend = FakeXasOrigin()
    session = OriginSession(backend, adopt_existing=True)
    req = OriginXasExportRequest((), tmp_path / "empty.opju")
    with pytest.raises(OriginSessionError, match="Origin Export requires at least one XAS Curve"):
        export_xas_project(session, req)


def test_xanes_export(tmp_path):
    backend = FakeXasOrigin()
    session = OriginSession(backend, adopt_existing=True)

    energy = np.linspace(8900.0, 9100.0, 50)
    mu_norm = 1.0 / (1.0 + np.exp(-(energy - 8980.0) / 5.0))
    item = OriginXasItem(
        title="Cu_foil_norm",
        sample_id="Cu_foil",
        kind=DataKind.MU_NORM,
        curves=(OriginXasCurve("Cu_foil", energy, mu_norm, Role.SERIES),),
    )

    req = OriginXasExportRequest((item,), tmp_path / "xanes.opju")
    result = export_xas_project(session, req)

    assert result == tmp_path / "xanes.opju"
    assert result.read_bytes() == b"OPJU-XAS"
    assert len(backend.books) == 1
    assert len(backend.graphs) == 1

    sheet = backend.books[0].sheets[0]
    assert sheet.columns[0][2] == "X"
    assert sheet.columns[0][3] == "eV"
    assert sheet.columns[1][2] == "Cu_foil"

    layer = backend.graphs[0].layer
    assert layer.axes["x"].title == "Energy (eV)"
    assert layer.axes["y"].title == "Normalized Absorption (a.u.)"


def test_exafs_k_and_r_space_export(tmp_path):
    backend = FakeXasOrigin()
    session = OriginSession(backend, adopt_existing=True)

    k = np.linspace(2.0, 14.0, 60)
    chi = np.sin(2.0 * k) * np.exp(-0.1 * k)
    item_k = OriginXasItem(
        title="Cu_chik2",
        sample_id="Cu_sample",
        kind=DataKind.CHI_K,
        k_weight=2,
        curves=(OriginXasCurve("Cu_chik2", k, chi, Role.SERIES),),
    )

    r = np.linspace(0.0, 6.0, 60)
    chir = np.exp(-((r - 2.5) ** 2) / 0.2)
    item_r = OriginXasItem(
        title="Cu_chir",
        sample_id="Cu_sample",
        kind=DataKind.CHI_R_MAG,
        curves=(OriginXasCurve("Cu_chir", r, chir, Role.SERIES),),
    )

    req = OriginXasExportRequest((item_k, item_r), tmp_path / "exafs.opju")
    result = export_xas_project(session, req)

    assert result.exists()
    assert len(backend.graphs) == 2

    # Graph 0 is k-space
    layer_k = backend.graphs[0].layer
    assert layer_k.axes["x"].title == "k (Å⁻¹)"
    assert "k^2χ(k)" in layer_k.axes["y"].title

    # Graph 1 is R-space
    layer_r = backend.graphs[1].layer
    assert layer_r.axes["x"].title == "r (Å)"
    assert "|χ(R)|" in layer_r.axes["y"].title


def test_exafs_fit_pair_export(tmp_path):
    backend = FakeXasOrigin()
    session = OriginSession(backend, adopt_existing=True)

    r = np.linspace(1.0, 3.5, 40)
    obs = np.sin(3.0 * r)
    calc = obs * 0.95

    item_fit = OriginXasItem(
        title="Cu_fit",
        sample_id="Cu_sample",
        kind=DataKind.CHI_R_MAG,
        curves=(
            OriginXasCurve("Data", r, obs, Role.OBSERVED),
            OriginXasCurve("Fit", r, calc, Role.CALCULATED),
        ),
    )

    req = OriginXasExportRequest((item_fit,), tmp_path / "fit.opju")
    export_xas_project(session, req)

    layer = backend.graphs[0].layer
    assert len(layer.plots) == 2
    assert layer.plots[0][3] == "s"  # Observed is scatter
    assert layer.plots[1][3] == "l"  # Calculated is line
