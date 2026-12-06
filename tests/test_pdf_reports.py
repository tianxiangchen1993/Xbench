from __future__ import annotations

import base64
import builtins
import os
import zipfile
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

os.environ.setdefault("MPLBACKEND", "Agg")

from matplotlib.figure import Figure  # noqa: E402

from xbench_app.pdf_reports import (  # noqa: E402
    ReportContext,
    ReportDependencyMissing,
    ReportEmptyView,
    ReportFile,
    ReportFormat,
    ReportImageBuildFailed,
    ReportInputMissing,
    ReportMode,
    ReportOverwriteRefused,
    build_report_figure,
    export_report,
)
from xbench_core.discovery import scan  # noqa: E402
from xbench_core.kinds import DataKind  # noqa: E402
from xbench_origin.style import PUBLICATION  # noqa: E402
from xbench_plot import preview_for_kind, save_png  # noqa: E402


class ImageSrcParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.sources: list[str] = []
        self.tags: list[str] = []

    def handle_starttag(self, tag, attrs) -> None:
        self.tags.append(tag)
        for name, value in attrs:
            if name == "src" and value is not None:
                self.sources.append(value)


def make_pdf_tree(root: Path) -> Path:
    processed = root / "S1"
    processed.mkdir(parents=True)
    q = np.linspace(0.5, 25.0, 160)
    sq = 1.0 + np.sin(q) * np.exp(-q / 18)
    gr = np.sin(q[:120] * 2.2) * np.exp(-q[:120] / 14)
    (processed / "S1-qmax25.sq").write_text(
        "\n".join(f"{x:.4f} {y:.6f}" for x, y in zip(q, sq, strict=True)) + "\n",
        encoding="utf-8",
    )
    (processed / "S1-qmax25.gr").write_text(
        "\n".join(f"{x:.4f} {y:.6f}" for x, y in zip(q[:120], gr, strict=True)) + "\n",
        encoding="utf-8",
    )
    (processed / "S1-qmax25.fq").write_text(
        "\n".join(f"{x:.4f} {np.sin(x):.6f}" for x in q[:80]) + "\n",
        encoding="utf-8",
    )
    return root


def make_context(root: Path) -> ReportContext:
    group = scan(make_pdf_tree(root)).groups["S1"]
    return ReportContext(
        sample_id="S1 <unsafe>",
        files=tuple(
            ReportFile(found.path, found.kind, found.sample_id, found.qmax, found.lorch)
            for found in group.files
        ),
        kinds=(DataKind.SQ, DataKind.GR),
        mode=ReportMode.OVERLAY,
        x_range=(0.0, 12.0),
        profile_name="publication",
        provenance=("source=<b>beamline</b>", 'note="quoted" & checked'),
        generated_at=datetime(2026, 1, 2, 3, 4, tzinfo=UTC),
    )


def same_kind_context(root: Path, mode: ReportMode) -> ReportContext:
    make_pdf_tree(root)
    extra = root / "S1" / "S1-qmax30.gr"
    extra.write_text(
        (root / "S1" / "S1-qmax25.gr").read_text(encoding="utf-8"), encoding="utf-8"
    )
    group = scan(root).groups["S1"]
    return ReportContext(
        sample_id="S1",
        files=tuple(
            ReportFile(found.path, found.kind, found.sample_id, found.qmax, found.lorch)
            for found in group.files
        ),
        kinds=(DataKind.GR,),
        mode=mode,
        x_range=None,
        profile_name="publication",
        provenance=(),
        generated_at=datetime(2026, 1, 2, tzinfo=UTC),
    )


class TestBaselinePlotAndSetup:
    def test_save_png_creates_parent_directory_and_real_file(self, tmp_path):
        group = scan(make_pdf_tree(tmp_path / "data")).groups["S1"]
        result = preview_for_kind(group, DataKind.GR)
        target = tmp_path / "nested" / "figure.png"

        written = save_png(result.figure, target, profile=PUBLICATION)

        assert written == target
        assert target.exists()
        assert target.stat().st_size > 10_000

    def test_setup_env_installs_gui_plot_and_report_dependencies(self):
        setup = Path("_setup_env.cmd").read_text(encoding="utf-8")

        assert '-e ".[gui,plot,report]"' in setup
        assert "import PySide6, matplotlib, numpy, docx, pptx, xbench_app" in setup


class TestReportExports:
    def test_report_q_axis_uses_mathtext_for_superscript_units(self, tmp_path):
        figure = build_report_figure(make_context(tmp_path / "data"))
        q_axis = next(axis for axis in figure.axes if axis.get_title() == "Q-space")

        assert "⁻" not in q_axis.get_xlabel()
        assert "$^{-1}$" in q_axis.get_xlabel()

    @pytest.mark.parametrize(
        ("suffix", "member_prefix"),
        [(".docx", "word/media/"), (".pptx", "ppt/media/")],
    )
    def test_zip_formats_embed_a_png_and_metadata(self, tmp_path, suffix, member_prefix):
        context = make_context(tmp_path / "data")
        target = tmp_path / f"report{suffix}"
        fmt = ReportFormat.DOCX if suffix == ".docx" else ReportFormat.PPTX

        written = export_report(context, target, fmt, overwrite=True)

        assert written == target
        with zipfile.ZipFile(target) as archive:
            members = archive.namelist()
            image_members = [name for name in members if name.startswith(member_prefix)]
            document_blob = b"\n".join(
                archive.read(name) for name in members if name.endswith(".xml")
            )
            assert image_members
            assert archive.read(image_members[0]).startswith(b"\x89PNG\r\n\x1a\n")
            assert b"S1 &lt;unsafe&gt;" in document_blob

    def test_png_export_is_a_real_composite_image(self, tmp_path):
        target = tmp_path / "report.png"

        export_report(make_context(tmp_path / "data"), target, ReportFormat.PNG, overwrite=True)

        with Image.open(target) as image:
            assert image.format == "PNG"
            assert image.size[0] >= 1000
            assert image.size[1] >= 600

    def test_html_is_self_contained_and_escapes_user_strings(self, tmp_path):
        target = tmp_path / "report.html"

        export_report(
            make_context(tmp_path / "data"), target, ReportFormat.HTML, overwrite=True
        )
        html = target.read_text(encoding="utf-8")
        parser = ImageSrcParser()
        parser.feed(html)

        assert "<script" not in html.lower()
        assert "http://" not in html.lower()
        assert "https://" not in html.lower()
        assert "S1 &lt;unsafe&gt;" in html
        assert "source=&lt;b&gt;beamline&lt;/b&gt;" in html
        assert parser.tags.count("script") == 0
        assert len(parser.sources) == 1
        assert parser.sources[0].startswith("data:image/png;base64,")
        decoded = base64.b64decode(parser.sources[0].split(",", 1)[1])
        assert decoded.startswith(b"\x89PNG\r\n\x1a\n")

    def test_snapshot_builds_two_axes_without_live_canvas(self, tmp_path):
        figure = build_report_figure(make_context(tmp_path / "data"))

        assert len(figure.axes) == 2
        assert [axis.get_title() for axis in figure.axes] == ["Q-space", "r-space"]

    def test_stack_mode_offsets_two_same_kind_curves(self, tmp_path):
        overlay = build_report_figure(
            same_kind_context(tmp_path / "overlay", ReportMode.OVERLAY)
        )
        stacked = build_report_figure(same_kind_context(tmp_path / "stack", ReportMode.STACK))

        overlay_y = overlay.axes[0].lines[-1].get_ydata()
        stacked_y = stacked.axes[0].lines[-1].get_ydata()
        assert not np.allclose(overlay_y, stacked_y)
        assert float(np.mean(stacked_y - overlay_y)) > 0.0

    def test_mixed_q_and_r_range_only_crops_real_space_axis(self, tmp_path):
        figure = build_report_figure(make_context(tmp_path / "data"))

        assert figure.axes[0].get_xlim() != pytest.approx((0.0, 12.0))
        assert figure.axes[1].get_xlim() == pytest.approx((0.0, 12.0))


class TestReportExportFailures:
    def test_existing_target_is_refused_by_default_and_overwrite_is_explicit(self, tmp_path):
        target = tmp_path / "report.png"
        original = b"old bytes"
        target.write_bytes(original)

        with pytest.raises(ReportOverwriteRefused):
            export_report(make_context(tmp_path / "data"), target, ReportFormat.PNG)
        assert target.read_bytes() == original

        export_report(
            make_context(tmp_path / "data2"), target, ReportFormat.PNG, overwrite=True
        )
        assert target.read_bytes() != original

    def test_atomic_image_failure_leaves_existing_bytes_unchanged(self, tmp_path, monkeypatch):
        target = tmp_path / "report.png"
        original = b"keep me"
        target.write_bytes(original)

        def fail_savefig(self, fname, **kwargs) -> None:
            raise OSError("forced image failure")

        monkeypatch.setattr(Figure, "savefig", fail_savefig)

        with pytest.raises(ReportImageBuildFailed):
            export_report(
                make_context(tmp_path / "data"), target, ReportFormat.PNG, overwrite=True
            )
        assert target.read_bytes() == original

    def test_missing_docx_dependency_is_typed(self, tmp_path, monkeypatch):
        real_import = builtins.__import__

        def block_docx(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "docx":
                raise ModuleNotFoundError("docx")
            return real_import(name, globals, locals, fromlist, level)

        monkeypatch.setattr(builtins, "__import__", block_docx)

        with pytest.raises(ReportDependencyMissing):
            export_report(
                make_context(tmp_path / "data"), tmp_path / "r.docx", ReportFormat.DOCX
            )

    def test_invalid_runtime_format_raises_without_creating_output(self, tmp_path):
        target = tmp_path / "invalid.report"

        with pytest.raises(AssertionError):
            export_report(make_context(tmp_path / "data"), target, "invalid-format")

        assert not target.exists()
    def test_empty_view_and_missing_input_are_typed_errors(self, tmp_path):
        empty = ReportContext(
            "S1",
            (),
            (DataKind.GR,),
            ReportMode.OVERLAY,
            None,
            "publication",
            (),
            datetime(2026, 1, 2, tzinfo=UTC),
        )
        with pytest.raises(ReportEmptyView):
            export_report(empty, tmp_path / "empty.png", ReportFormat.PNG)

        stale = ReportContext(
            "S1",
            (ReportFile(tmp_path / "missing.gr", DataKind.GR, "S1", 25.0, False),),
            (DataKind.GR,),
            ReportMode.OVERLAY,
            None,
            "publication",
            (),
            datetime(2026, 1, 2, tzinfo=UTC),
        )
        with pytest.raises(ReportInputMissing):
            export_report(stale, tmp_path / "stale.png", ReportFormat.PNG)

