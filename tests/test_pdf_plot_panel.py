"""Native suffix-paged PDF plot panel behavior."""

from __future__ import annotations

import os

import numpy as np
import pytest
from matplotlib.figure import Figure

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLBACKEND", "QtAgg")

pytest.importorskip("PySide6")
pytest.importorskip("matplotlib")

from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QLabel,
    QPushButton,
    QTabWidget,
    QWidget,
)

from xbench_app.panes.preview_pane import PreviewPane  # noqa: E402
from xbench_app.pdf_plot_panel import (  # noqa: E402
    PdfPlotItem,
    PdfPlotPanel,
    PdfPlotPayload,
    PdfPlotVisualState,
)
from xbench_core.kinds import DataKind  # noqa: E402
from xbench_origin.style import Role  # noqa: E402
from xbench_plot import Curve, PreviewResult, build_figure  # noqa: E402
from xbench_plot.pdf_views import is_q_space_kind, is_real_space_kind  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _curve(label: str, y: np.ndarray, *, index: int = 0) -> Curve:
    x = np.array([1.0, 2.0, 3.0])
    return Curve(label, x, y, Role.SERIES, index)


def _payload(*, warning: str = "") -> PdfPlotPayload:
    q_item = PdfPlotItem(
        source_id="sq-file",
        title="S1-qmax20.sq",
        kind=DataKind.SQ,
        curves=(_curve("S(Q)", np.array([1.0, 1.2, 1.0])),),
        qmax=20.0,
    )
    r_item = PdfPlotItem(
        source_id="gr-file",
        title="S1-qmax20.gr",
        kind=DataKind.GR,
        curves=(
            _curve("G(r) A", np.array([0.0, 2.0, 0.0]), index=0),
            _curve("G(r) B", np.array([1.0, 1.0, 1.0]), index=1),
        ),
        qmax=20.0,
        warnings=(warning,) if warning else (),
    )
    return PdfPlotPayload(items=(q_item, r_item))


@pytest.fixture
def panel(qapp):
    widget = PdfPlotPanel()
    widget.show()
    qapp.processEvents()
    yield widget
    widget.close()


class TestBaselineCharacterization:
    def test_existing_preview_clear_forgets_exportable_result(self, qapp):
        """Given an old preview result; When emptied; Then export state is forgotten."""
        pane = PreviewPane()
        figure = Figure(figsize=(2, 2), dpi=100)
        result = PreviewResult(figure, DataKind.GR, curve_count=1)

        pane.show_result(result, "publication")
        pane._show_empty("Empty state")

        assert pane.result is None
        assert not pane.save_button.isEnabled()
        assert pane.figure is not figure
        pane.close()

    def test_existing_figure_and_kind_routes_are_stable(self):
        """Given PDF kinds; When routed and drawn; Then Q/r axes stay distinct."""
        q_kinds = [kind for kind in DataKind if is_q_space_kind(kind)]
        r_kinds = [kind for kind in DataKind if is_real_space_kind(kind)]
        figure = build_figure(DataKind.SQ, [_curve("S(Q)", np.array([1.0, 1.1, 1.0]))])

        assert q_kinds == [DataKind.IQ, DataKind.SQ, DataKind.FQ]
        assert r_kinds == [DataKind.GR, DataKind.GR_LORCH, DataKind.FGR]
        assert figure.axes[0].get_xlabel() == "Q (Å$^{-1}$)"
        assert figure.axes[0].get_legend() is not None


class TestPdfPlotPanel:
    @staticmethod
    def _qmax_item(
        sample: str,
        qmax: float,
        kind: DataKind,
        level: float,
    ) -> PdfPlotItem:
        label = f"{sample} Qmax {qmax:g}"
        return PdfPlotItem(
            source_id=f"{sample}-{kind.value}-{qmax:g}",
            title=f"{sample}-qmax{qmax:g}.{kind.value}",
            kind=kind,
            curves=(_curve(label, np.full(3, level)),),
            qmax=qmax,
            sample_id=sample,
        )

    def test_supported_suffixes_have_fixed_separate_pages(self, panel):
        """Given the plot panel; When empty; Then every PDF suffix has its own page."""
        tabs = panel.findChild(QTabWidget, "PdfPlotKindTabs")

        assert tabs is not None
        assert [tabs.tabText(index) for index in range(tabs.count())] == [
            "I(Q) · .iq",
            "S(Q) · .sq",
            "F(Q) · .fq",
            "G(r) · .gr",
            "Lorch G(r) · .lorch.gr",
            "FGR · .fgr",
        ]

    def test_mixed_suffix_curves_render_only_on_their_own_pages(self, panel):
        """Given mixed suffixes; When rendered; Then no page receives another suffix."""
        payload = PdfPlotPayload(
            (
                PdfPlotItem(
                    "iq",
                    "sample.iq",
                    DataKind.IQ,
                    (_curve("I(Q) only", np.array([1.0, 1.1, 1.2])),),
                ),
                PdfPlotItem(
                    "sq",
                    "sample.sq",
                    DataKind.SQ,
                    (_curve("S(Q) only", np.array([2.0, 2.1, 2.2])),),
                ),
            )
        )

        panel.set_selected_payload(payload)

        iq_labels = panel.axes_for_kind(DataKind.IQ).get_legend_handles_labels()[1]
        sq_labels = panel.axes_for_kind(DataKind.SQ).get_legend_handles_labels()[1]
        assert "I(Q) only" in iq_labels and "S(Q) only" not in iq_labels
        assert "S(Q) only" in sq_labels and "I(Q) only" not in sq_labels

    def test_first_populated_suffix_page_becomes_current(self, panel):
        """Given only FGR data; When rendered; Then its suffix page becomes current."""
        item = PdfPlotItem(
            "fgr",
            "sample.fgr",
            DataKind.FGR,
            (_curve("FGR", np.array([0.0, 1.0, 0.0])),),
        )

        panel.set_selected_payload(PdfPlotPayload((item,)))

        assert panel.current_kind is DataKind.FGR

    def test_sq_stack_groups_samples_and_places_high_qmax_lower(self, panel, qapp):
        """Given mixed samples/Qmax; When stacked; Then groups and layers are ordered."""
        payload = PdfPlotPayload(
            (
                self._qmax_item("Sample-B", 20.0, DataKind.SQ, 0.0),
                self._qmax_item("Sample-A", 20.0, DataKind.SQ, 0.0),
                self._qmax_item("Sample-B", 30.0, DataKind.SQ, 0.0),
                self._qmax_item("Sample-A", 30.0, DataKind.SQ, 0.0),
            )
        )

        panel.set_selected_payload(payload)
        panel.mode_combo.setCurrentText("stack")
        qapp.processEvents()

        axes = panel.axes_for_kind(DataKind.SQ)
        labels = axes.get_legend_handles_labels()[1]
        series = [line for line in axes.lines if line.get_label() in labels]
        assert labels == [
            "Sample-A Qmax 30",
            "Sample-A Qmax 20",
            "Sample-B Qmax 30",
            "Sample-B Qmax 20",
        ]
        assert [float(line.get_ydata()[0]) for line in series] == pytest.approx(
            [0.0, 1.2, 2.4, 3.6]
        )

    @pytest.mark.parametrize("kind", [DataKind.SQ, DataKind.FQ])
    def test_sq_fq_use_one_consistent_distinct_color_per_qmax(self, panel, kind):
        """Given repeated Qmax values; When drawn; Then color encodes Qmax."""
        payload = PdfPlotPayload(
            (
                self._qmax_item("Sample-B", 20.0, kind, 0.0),
                self._qmax_item("Sample-A", 30.0, kind, 0.0),
                self._qmax_item("Sample-A", 20.0, kind, 0.0),
                self._qmax_item("Sample-B", 30.0, kind, 0.0),
            )
        )

        panel.set_selected_payload(payload)

        axes = panel.axes_for_kind(kind)
        colors = {
            line.get_label(): line.get_color()
            for line in axes.lines
            if not line.get_label().startswith("_")
        }
        assert colors["Sample-A Qmax 30"] == colors["Sample-B Qmax 30"]
        assert colors["Sample-A Qmax 20"] == colors["Sample-B Qmax 20"]
        assert colors["Sample-A Qmax 30"] != colors["Sample-A Qmax 20"]

    def test_empty_state_is_truthful_and_not_exportable(self, panel):
        """Given no selected curves; When the panel is shown; Then it is empty."""
        button = panel.findChild(QPushButton, "PdfPlotExportButton")
        status = panel.findChild(QLabel, "PdfPlotStatusLabel")

        assert panel.visual_state is PdfPlotVisualState.EMPTY
        assert button is not None and not button.isEnabled()
        assert status is not None and "Not selected" in status.text()

    def test_payload_routes_q_and_r_curves_to_separate_canvases(self, panel, qapp):
        """Given mixed Q/r payload; When selected; Then each region draws its own axis."""
        panel.set_selected_payload(_payload(warning="S1-qmax20.gr: clipped header"))
        qapp.processEvents()

        assert panel.visual_state is PdfPlotVisualState.PARTIAL_WARNING
        assert panel.q_axes.get_xlabel() == "Q (Å$^{-1}$)"
        assert panel.r_axes.get_xlabel() == "r (Å)"
        assert len(panel.q_axes.lines) == 2
        assert len(panel.r_axes.lines) == 3
        assert "clipped header" in panel.warning_text
    def test_many_warnings_stay_in_a_compact_single_line_banner(self, panel, qapp):
        source = _payload().items[0]
        item = PdfPlotItem(
            source.source_id,
            source.title,
            source.kind,
            source.curves,
            warnings=tuple(f"warning {index}" for index in range(30)),
        )

        panel.set_selected_payload(PdfPlotPayload((item,)))
        qapp.processEvents()

        label = panel.warning_label
        assert label.maximumHeight() <= 40
        assert "\n" not in label.text()
        assert "30 warnings" in label.text()
        assert "warning 29" in label.toolTip()

    def test_stack_mode_offsets_without_mutating_payload(self, panel, qapp):
        """Given selected r curves; When stacked; Then later traces move upward."""
        payload = _payload()
        original = payload.items[1].curves[1].y.copy()

        panel.set_selected_payload(payload)
        overlay_y = panel.r_axes.lines[-1].get_ydata().copy()
        panel.mode_combo.setCurrentText("stack")
        qapp.processEvents()

        stacked_y = panel.r_axes.lines[-1].get_ydata()
        assert np.all(stacked_y > overlay_y)
        assert np.array_equal(payload.items[1].curves[1].y, original)

    def test_invalid_r_range_keeps_last_valid_axes_and_reports_error(self, panel, qapp):
        """Given a valid r viewport; When an invalid edit is applied; Then axes stay put."""
        panel.set_selected_payload(_payload())
        panel.set_r_range(1.0, 2.5)
        valid_limits = panel.r_axes.get_xlim()

        panel.set_r_range(3.0, 2.0)
        qapp.processEvents()

        assert panel.visual_state is PdfPlotVisualState.ERROR
        assert panel.r_axes.get_xlim() == pytest.approx(valid_limits)
        assert "stop must be greater than start" in panel.warning_text

    def test_reset_range_restores_ready_state(self, panel):
        """Given an invalid range state; When reset; Then the payload is ready again."""
        panel.set_selected_payload(_payload())
        panel.set_r_range(1.0, 2.5)
        panel.set_r_range(3.0, 2.0)

        panel.reset_r_range()

        assert panel.visual_state is PdfPlotVisualState.READY
        assert panel.r_axes.get_xlim()[1] >= 3.0

    def test_busy_blocks_export_signal(self, panel):
        """Given exportable curves; When busy; Then export cannot fire."""
        count = 0

        def record_export() -> None:
            nonlocal count
            count += 1

        panel.set_selected_payload(_payload())
        panel.export_requested.connect(record_export)
        panel.set_busy(True)
        panel.export_button.click()

        assert panel.visual_state is PdfPlotVisualState.LOADING
        assert not panel.export_button.isEnabled()
        assert count == 0

    def test_clear_removes_stale_payload_and_axes(self, panel):
        """Given a rendered payload; When cleared; Then no old figure remains exportable."""
        panel.set_selected_payload(_payload())
        old_q_axes = panel.q_axes

        panel.clear()

        assert panel.visual_state is PdfPlotVisualState.EMPTY
        assert panel.q_axes is not old_q_axes
        assert not panel.export_button.isEnabled()

    def test_blank_warning_payload_is_actionable(self, panel):
        """Given a malformed blank warning; When rendered; Then the user sees a reason."""
        panel.set_selected_payload(_payload(warning="   "))

        assert panel.visual_state is PdfPlotVisualState.PARTIAL_WARNING
        assert "Empty warning" in panel.warning_text

    def test_controls_have_stable_names_and_accessible_labels(self, panel):
        """Given tests and keyboard tools; When locating controls; Then names are stable."""
        for name in (
            "PdfPlotModeCombo",
            "PdfPlotRMinSpin",
            "PdfPlotRMaxSpin",
            "PdfPlotApplyRangeButton",
            "PdfPlotResetRangeButton",
            "PdfPlotExportButton",
            "PdfPlotKindTabs",
            "PdfPlotIqCanvas",
            "PdfPlotSqCanvas",
            "PdfPlotFqCanvas",
            "PdfPlotGrCanvas",
            "PdfPlotLorchGrCanvas",
            "PdfPlotFgrCanvas",
        ):
            child = panel.findChild(QWidget, name)
            assert child is not None, name
            assert child.accessibleName(), name


class TestManualQaArtifacts:
    def test_widget_screenshots_and_manifest_are_recorded(self, panel, qapp, tmp_path):
        """Given the QA scenario; When states are exercised; Then artifacts exist."""
        # Under pytest's tmp dir, not the repo: evidence is output, not source.
        evidence_dir = tmp_path / "task-06-panel"
        evidence_dir.mkdir()
        panel.set_selected_payload(_payload(warning="S1-qmax20.gr: clipped header"))
        panel.set_r_range(1.0, 2.5)
        panel.mode_combo.setCurrentText("stack")
        qapp.processEvents()
        panel.grab().save(str(evidence_dir / "task-06-panel.png"))
        panel.q_canvas.grab().save(str(evidence_dir / "task-06-q-canvas.png"))
        panel.r_canvas.grab().save(str(evidence_dir / "task-06-r-canvas.png"))

        panel.set_r_range(3.0, 2.0)
        qapp.processEvents()
        panel.grab().save(str(evidence_dir / "task-06-negative.png"))
        negative_text = evidence_dir / "task-06-negative.txt"
        negative_text.write_text(panel.warning_text + "\n", encoding="utf-8")

        panel.clear()
        manifest = evidence_dir / "state-manifest.txt"
        manifest.write_text(
            "\n".join(
                (
                    "scenario=select/deselect mixed Q/r fixture",
                    "route.q=1 item, 1 curve, q axes Q",
                    "route.r=1 item, 2 curves, r axes r",
                    "mode=overlay then stack",
                    "valid_range=(1.0, 2.5)",
                    "invalid_range=(3.0, 2.0)",
                    "last_valid_axes=(1.0, 2.5)",
                    "bad_path=malformed warning payload",
                    f"clear_state={panel.visual_state}",
                )
            )
            + "\n",
            encoding="utf-8",
        )

        for path in (
            evidence_dir / "task-06-panel.png",
            evidence_dir / "task-06-q-canvas.png",
            evidence_dir / "task-06-r-canvas.png",
            evidence_dir / "task-06-negative.png",
            negative_text,
            manifest,
        ):
            assert path.exists() and path.stat().st_size > 0
