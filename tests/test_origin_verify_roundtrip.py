"""Unit tests for Origin save/reopen pixel verification helpers."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from xbench_origin.errors import OriginSessionError, VerificationError
from xbench_origin.session import OriginSession
from xbench_origin.verify import export_graph_pngs, verify_project_roundtrip


class _FakeGraph:
    def __init__(self, name: str, color: tuple[int, int, int] = (255, 255, 255)) -> None:
        self.lname = name
        self.name = name
        self.color = color

    def save_fig(self, path: str, **kwargs) -> str:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8), color=self.color).save(out)
        return str(out)


class _FakeBackend:
    def __init__(self, graphs: list[_FakeGraph]) -> None:
        self.po = object()
        self.graphs = list(graphs)
        self._snapshot = list(graphs)

    def set_show(self, _visible: bool) -> None:
        return

    def new(self) -> None:
        self.graphs = []

    def pages(self, kind: str):
        return iter(self.graphs if kind == "g" else ())

    def open(self, _path: str, readonly: bool = True, asksave: bool = False) -> bool:
        self.graphs = list(self._snapshot)
        return True

    def save(self, path: str) -> bool:
        Path(path).write_bytes(b"OPJU")
        self._snapshot = list(self.graphs)
        return True

    def detach(self) -> None:
        return

    def exit(self) -> None:
        return


def test_export_graph_pngs_writes_one_file_per_page(tmp_path):
    backend = _FakeBackend([_FakeGraph("Page A"), _FakeGraph("Page B")])
    session = OriginSession(backend, adopt_existing=True)
    exported = export_graph_pngs(session, tmp_path / "out", width_px=64)
    assert set(exported) == {"Page A", "Page B"}
    assert all(path.exists() for path in exported.values())


def test_export_graph_pngs_requires_graphs(tmp_path):
    backend = _FakeBackend([])
    session = OriginSession(backend, adopt_existing=True)
    with pytest.raises(OriginSessionError, match="No exportable"):
        export_graph_pngs(session, tmp_path / "out")


def test_verify_project_roundtrip_passes_identical_render(tmp_path):
    backend = _FakeBackend([_FakeGraph("G(r)")])
    # Pretend graphs are live before save.
    session = OriginSession(backend, adopt_existing=True)
    preview = export_graph_pngs(session, tmp_path / "preview", width_px=64)
    project = tmp_path / "proj.opju"
    session.save_project(project)
    results = verify_project_roundtrip(
        session, project, preview, tmp_path / "verify", width_px=64
    )
    assert results["G(r)"].matches


def test_verify_project_roundtrip_detects_mismatch(tmp_path):
    preview_graph = _FakeGraph("G(r)", color=(255, 255, 255))
    backend = _FakeBackend([preview_graph])
    session = OriginSession(backend, adopt_existing=True)
    preview = export_graph_pngs(session, tmp_path / "preview", width_px=64)
    project = tmp_path / "proj.opju"
    session.save_project(project)
    # After reopen, render a different colour.
    backend._snapshot = [_FakeGraph("G(r)", color=(0, 0, 0))]
    with pytest.raises(VerificationError, match="Pixel comparison failed"):
        verify_project_roundtrip(
            session, project, preview, tmp_path / "verify", width_px=64
        )
