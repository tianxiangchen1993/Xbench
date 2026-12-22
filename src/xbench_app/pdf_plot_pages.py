"""Suffix-specific native plot pages for the PDF workbench."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from matplotlib.axes import Axes
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from xbench_core.kinds import DataKind
from xbench_plot.pdf_views import PdfViewState

from .pdf_plot_models import PdfPlotPayload
from .pdf_plot_rendering import (
    PdfPlotRegion,
    placeholder_figure,
    plot_figure,
    rendered_region,
)

__all__ = ["PDF_PLOT_PAGE_SPECS", "PdfPlotPageSpec", "PdfPlotPages"]


@dataclass(frozen=True, slots=True)
class PdfPlotPageSpec:
    """Stable identity and routing for one file-suffix page."""

    kind: DataKind
    tab_text: str
    empty_text: str
    canvas_name: str
    accessible_name: str
    region: PdfPlotRegion


PDF_PLOT_PAGE_SPECS: Final[tuple[PdfPlotPageSpec, ...]] = (
    PdfPlotPageSpec(
        DataKind.IQ,
        "I(Q) · .iq",
        "Not selected .iq File",
        "PdfPlotIqCanvas",
        "I(Q) .iq plot",
        PdfPlotRegion.Q,
    ),
    PdfPlotPageSpec(
        DataKind.SQ,
        "S(Q) · .sq",
        "Not selected .sq File",
        "PdfPlotSqCanvas",
        "S(Q) .sq plot",
        PdfPlotRegion.Q,
    ),
    PdfPlotPageSpec(
        DataKind.FQ,
        "F(Q) · .fq",
        "Not selected .fq File",
        "PdfPlotFqCanvas",
        "F(Q) .fq plot",
        PdfPlotRegion.Q,
    ),
    PdfPlotPageSpec(
        DataKind.GR,
        "G(r) · .gr",
        "Not selected .gr File",
        "PdfPlotGrCanvas",
        "G(r) .gr plot",
        PdfPlotRegion.R,
    ),
    PdfPlotPageSpec(
        DataKind.GR_LORCH,
        "Lorch G(r) · .lorch.gr",
        "Not selected .lorch.gr File",
        "PdfPlotLorchGrCanvas",
        "Lorch G(r) .lorch.gr plot",
        PdfPlotRegion.R,
    ),
    PdfPlotPageSpec(
        DataKind.FGR,
        "FGR · .fgr",
        "Not selected .fgr File",
        "PdfPlotFgrCanvas",
        "FGR .fgr plot",
        PdfPlotRegion.R,
    ),
)


class PdfPlotPages(QWidget):
    """Own one fixed tab and Matplotlib canvas per supported PDF suffix."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("PdfPlotKindTabs")
        self.tabs.setAccessibleName("PDF file suffix plot pages")
        self._canvases: dict[DataKind, FigureCanvasQTAgg] = {}
        self._layouts: dict[DataKind, QVBoxLayout] = {}
        self._indexes: dict[DataKind, int] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.tabs)
        for spec in PDF_PLOT_PAGE_SPECS:
            self._add_page(spec)

    @property
    def current_kind(self) -> DataKind:
        return PDF_PLOT_PAGE_SPECS[self.tabs.currentIndex()].kind

    def axes_for_kind(self, kind: DataKind) -> Axes:
        """Return the sole axes belonging to an exact suffix page."""
        return self._canvases[kind].figure.axes[0]

    def canvas_for_kind(self, kind: DataKind) -> FigureCanvasQTAgg:
        return self._canvases[kind]

    def render(self, payload: PdfPlotPayload, view_state: PdfViewState) -> None:
        """Render every page from only the items matching its exact kind."""
        populated: set[DataKind] = set()
        for spec in PDF_PLOT_PAGE_SPECS:
            items = tuple(item for item in payload.items if item.kind is spec.kind)
            if items:
                populated.add(spec.kind)
                subset = PdfPlotPayload(items)
                rendered = rendered_region(subset, spec.region, view_state)
                figure = plot_figure(rendered, spec.region, view_state)
            else:
                figure = placeholder_figure(spec.empty_text)
            self._replace_canvas(spec, figure)

        if populated and self.current_kind not in populated:
            first = next(spec.kind for spec in PDF_PLOT_PAGE_SPECS if spec.kind in populated)
            self.tabs.setCurrentIndex(self._indexes[first])

    def clear(self) -> None:
        """Restore suffix-specific placeholders and the first page."""
        for spec in PDF_PLOT_PAGE_SPECS:
            self._replace_canvas(spec, placeholder_figure(spec.empty_text))
        self.tabs.setCurrentIndex(0)

    def _add_page(self, spec: PdfPlotPageSpec) -> None:
        page = QWidget()
        page.setAccessibleName(f"{spec.tab_text} Plot pages")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        canvas = FigureCanvasQTAgg(Figure(figsize=(5, 4), dpi=100, layout="constrained"))
        canvas.setObjectName(spec.canvas_name)
        canvas.setAccessibleName(spec.accessible_name)
        layout.addWidget(canvas)
        index = self.tabs.addTab(page, spec.tab_text)
        self.tabs.setTabToolTip(index, f"Show only {spec.tab_text} File")
        self._canvases[spec.kind] = canvas
        self._layouts[spec.kind] = layout
        self._indexes[spec.kind] = index

    def _replace_canvas(self, spec: PdfPlotPageSpec, figure: Figure) -> None:
        old = self._canvases[spec.kind]
        canvas = FigureCanvasQTAgg(figure)
        canvas.setObjectName(spec.canvas_name)
        canvas.setAccessibleName(spec.accessible_name)
        self._layouts[spec.kind].replaceWidget(old, canvas)
        old.setParent(None)
        old.deleteLater()
        canvas.draw_idle()
        self._canvases[spec.kind] = canvas

