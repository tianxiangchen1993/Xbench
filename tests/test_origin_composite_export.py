"""Tests for OriginPro multi-technique composite export."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from xbench_core.kinds import DataKind
from xbench_origin.composite_project import (
    OriginCompositeExportRequest,
    export_composite_project,
)
from xbench_origin.errors import OriginSessionError
from xbench_origin.pdf_project import OriginPdfCurve, OriginPdfItem
from xbench_origin.session import OriginSession
from xbench_origin.style import Role
from xbench_origin.xas_project import OriginXasCurve, OriginXasItem
from xbench_origin.xrd_project import OriginXrdCurve, OriginXrdItem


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
        self.name = name
        self.layer = FakeLayer()
        self.saved_figs: list[Path] = []

    def __getitem__(self, _index: int) -> FakeLayer:
        return self.layer

    def save_fig(self, path: str, **kwargs) -> str:
        from PIL import Image

        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8), color=(255, 255, 255)).save(out)
        self.saved_figs.append(out)
        return str(out)


class FakeCompositeOrigin:
    def __init__(self) -> None:
        self.po = object()
        self.books: list[FakeBook] = []
        self.graphs: list[FakeGraph] = []
        self.saved_paths: list[Path] = []

    def set_show(self, _visible: bool) -> None:
        return

    def new(self) -> None:
        return

    def pages(self, kind: str):
        if kind == "g":
            return iter(self.graphs)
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
        Path(path).write_bytes(b"OPJU-COMPOSITE")
        self._snapshot = list(self.graphs)
        return True

    def open(self, _path: str, readonly: bool = True, asksave: bool = False) -> bool:
        if hasattr(self, "_snapshot"):
            self.graphs = list(self._snapshot)
        return True

    def detach(self) -> None:
        return

    def exit(self) -> None:
        return


def test_empty_composite_request_raises(tmp_path):
    backend = FakeCompositeOrigin()
    session = OriginSession(backend, adopt_existing=True)
    req = OriginCompositeExportRequest(tmp_path / "empty.opju")
    with pytest.raises(OriginSessionError, match="requires at least one"):
        export_composite_project(session, req)


def test_mixed_pdf_xrd_xas_composite_export(tmp_path):
    backend = FakeCompositeOrigin()
    session = OriginSession(backend, adopt_existing=True)

    arr = np.array([1.0, 2.0, 3.0])

    pdf_item = OriginPdfItem(
        title="FePt_gr",
        kind=DataKind.GR,
        curves=(OriginPdfCurve("FePt", arr, arr, Role.SERIES),),
        sample_id="FePt",
    )

    xrd_item = OriginXrdItem(
        title="FePt_xrd",
        sample_id="FePt",
        curves=(OriginXrdCurve("FePt", arr, arr * 10, Role.SERIES),),
        axis_kind="2theta",
    )

    xas_item = OriginXasItem(
        title="FePt_xanes",
        sample_id="FePt",
        kind=DataKind.MU_NORM,
        curves=(OriginXasCurve("FePt", arr + 7000, arr, Role.SERIES),),
    )

    req = OriginCompositeExportRequest(
        destination=tmp_path / "composite.opju",
        pdf_items=(pdf_item,),
        xrd_items=(xrd_item,),
        xas_items=(xas_item,),
    )

    result = export_composite_project(session, req)
    assert result == tmp_path / "composite.opju"
    assert result.read_bytes() == b"OPJU-COMPOSITE"

    # We should have 3 workbooks and 3 graph pages
    assert len(backend.books) == 3
    assert len(backend.graphs) == 3

    graph_names = [g.lname for g in backend.graphs]
    assert any("gr" in g for g in graph_names)
    assert any("xrd" in g for g in graph_names)
    assert any("nor" in g for g in graph_names)


def test_composite_export_with_verify(tmp_path):
    """verify_dir triggers preview save reopen pixel compare."""
    backend = FakeCompositeOrigin()
    session = OriginSession(backend, adopt_existing=True)
    x = np.linspace(0, 10, 20)
    pdf_item = OriginPdfItem(
        title="s1-gr",
        kind=DataKind.GR,
        curves=(OriginPdfCurve("s1", x, np.sin(x), Role.SERIES),),
        sample_id="s1",
    )
    req = OriginCompositeExportRequest(
        destination=tmp_path / "verified.opju",
        pdf_items=(pdf_item,),
        verify_dir=tmp_path / "verify",
    )
    result = export_composite_project(session, req)
    assert result == tmp_path / "verified.opju"
    assert (tmp_path / "verify" / "preview").exists()
    assert (tmp_path / "verify" / "exported").exists()
    assert backend.graphs
