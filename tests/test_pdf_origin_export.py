"""Native PDF selections exported as Origin worksheets and graph pages."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from xbench_core.kinds import DataKind
from xbench_origin.pdf_project import (
    OriginPdfCurve,
    OriginPdfExportRequest,
    OriginPdfItem,
    export_pdf_project,
)
from xbench_origin.session import OriginSession
from xbench_origin.style import Role


class FakeSheet:
    def __init__(self) -> None:
        self.lname = ""
        self.columns: list[tuple[int, list[float], str, str]] = []

    def from_list(
        self,
        column: int,
        values: list[float],
        label: str,
        _units: str = "",
        _comments: str = "",
        axis: str = "",
    ) -> None:
        self.columns.append((column, values, label, axis))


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


class FakePdfOrigin:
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
        Path(path).write_bytes(b"OPJU")
        return True

    def open(self, _path: str, readonly: bool = True, asksave: bool = False) -> bool:
        return readonly and not asksave

    def detach(self) -> None:
        return

    def exit(self) -> None:
        return


def test_selected_pdf_curves_create_origin_workbooks_graphs_and_project(tmp_path):
    backend = FakePdfOrigin()
    x = np.array([0.0, 1.0, 2.0])
    item = OriginPdfItem(
        "sample.gr",
        DataKind.GR,
        (OriginPdfCurve("sample", x, x + 1, Role.SERIES, 0),),
    )

    request = OriginPdfExportRequest((item,), tmp_path / "selected.opju")
    result = export_pdf_project(OriginSession(backend, adopt_existing=True), request)

    assert result == tmp_path / "selected.opju"
    assert result.read_bytes() == b"OPJU"
    assert backend.saved_paths == [result.resolve()]
    assert not list(tmp_path.glob(".partial-*"))
    assert len(backend.books) == 1
    assert len(backend.graphs) == 1
    assert [column[3] for column in backend.books[0].sheets[0].columns] == ["X", "Y"]
    layer = backend.graphs[0].layer
    assert layer.rescaled
    assert layer.axes["x"].title.startswith("r")
    assert layer.axes["y"].title.startswith("G(r)")
    assert layer.plots[0][3] == "l"

def test_each_sample_and_kind_gets_its_own_graph_page(tmp_path):
    """One page per (sample, kind) — a page mixing samples is not a figure.

    Everything of one kind used to land on a single page, so a folder holding
    four samples produced one G(r) graph with four overlaid curves.  Splitting
    those apart afterwards is manual work in Origin, and it is work nobody
    should have to redo on every export.
    """
    backend = FakePdfOrigin()
    x = np.array([0.0, 1.0, 2.0])
    items = (
        OriginPdfItem(
            "A-qmax20.gr", DataKind.GR, (OriginPdfCurve("A", x, x, Role.SERIES),), "A"
        ),
        OriginPdfItem(
            "B-qmax20.gr",
            DataKind.GR,
            (OriginPdfCurve("B", x, x + 1, Role.SERIES),),
            "B",
        ),
        OriginPdfItem(
            "A-qmax20.sq",
            DataKind.SQ,
            (OriginPdfCurve("A", x, x + 2, Role.SERIES),),
            "A",
        ),
    )

    export_pdf_project(
        OriginSession(backend, adopt_existing=True),
        OriginPdfExportRequest(items, tmp_path / "selected.opju"),
    )

    assert [graph.lname for graph in backend.graphs] == [
        f"A {DataKind.GR.value}",
        f"B {DataKind.GR.value}",
        f"A {DataKind.SQ.value}",
    ]
    # Worksheets stay grouped by kind: one book per file type.
    assert [book.lname for book in backend.books] == [
        DataKind.GR.value,
        DataKind.SQ.value,
    ]
    for graph in backend.graphs:
        assert len(graph.layer.plots) == 1, "Only this sample belongs on this plot"


def test_two_files_of_one_sample_and_kind_stay_on_one_page(tmp_path):
    """Two Qmax cuts of the same G(r) are one comparison, not two figures."""
    backend = FakePdfOrigin()
    x = np.array([0.0, 1.0, 2.0])
    items = (
        OriginPdfItem(
            "A-qmax20.gr", DataKind.GR, (OriginPdfCurve("qmax20", x, x, Role.SERIES),), "A"
        ),
        OriginPdfItem(
            "A-qmax25.gr",
            DataKind.GR,
            (OriginPdfCurve("qmax25", x, x + 1, Role.SERIES, 1),),
            "A",
        ),
    )

    export_pdf_project(
        OriginSession(backend, adopt_existing=True),
        OriginPdfExportRequest(items, tmp_path / "selected.opju"),
    )

    assert len(backend.graphs) == 1
    assert len(backend.books[0].sheets) == 2, "Every file retains its own worksheet"
    assert len(backend.graphs[0].layer.plots) == 2


def test_a_fit_keeps_its_observed_calculated_and_difference_together(tmp_path):
    """Splitting per sample must not split a fit into three pages."""
    backend = FakePdfOrigin()
    x = np.array([0.0, 1.0, 2.0])
    item = OriginPdfItem(
        "A.fgr",
        DataKind.FGR,
        (
            OriginPdfCurve("Gobs", x, x, Role.OBSERVED),
            OriginPdfCurve("Gcalc", x, x + 1, Role.CALCULATED),
            OriginPdfCurve("diff", x, x - 1, Role.DIFFERENCE),
        ),
        "A",
    )

    export_pdf_project(
        OriginSession(backend, adopt_existing=True),
        OriginPdfExportRequest((item,), tmp_path / "selected.opju"),
    )

    assert len(backend.graphs) == 1
    assert [plot[3] for plot in backend.graphs[0].layer.plots] == ["s", "l", "l"]


def test_a_file_without_a_sample_id_is_never_merged_with_another(tmp_path):
    backend = FakePdfOrigin()
    x = np.array([0.0, 1.0])
    items = (
        OriginPdfItem("one.gr", DataKind.GR, (OriginPdfCurve("one", x, x, Role.SERIES),)),
        OriginPdfItem("two.gr", DataKind.GR, (OriginPdfCurve("two", x, x, Role.SERIES),)),
    )

    export_pdf_project(
        OriginSession(backend, adopt_existing=True),
        OriginPdfExportRequest(items, tmp_path / "selected.opju"),
    )

    assert len(backend.graphs) == 2


def test_existing_origin_project_is_never_overwritten(tmp_path):
    backend = FakePdfOrigin()
    x = np.array([0.0, 1.0])
    item = OriginPdfItem(
        "sample.gr",
        DataKind.GR,
        (OriginPdfCurve("sample", x, x, Role.SERIES),),
    )
    target = tmp_path / "selected.opju"
    target.write_bytes(b"IMPORTANT")

    result = export_pdf_project(
        OriginSession(backend, adopt_existing=True),
        OriginPdfExportRequest((item,), target),
    )

    assert result == tmp_path / "selected_1.opju"
    assert result.read_bytes() == b"OPJU"
    assert target.read_bytes() == b"IMPORTANT"
