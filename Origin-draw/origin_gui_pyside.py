"""PySide6 interface for the total scattering worker, sample review and export jobs."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Final, Literal, ParamSpec, final
from uuid import uuid4

_suite = Path(__file__).resolve().parents[1]
for _src in (_suite / "xbench" / "src", _suite / "src"):
    if (_src / "xbench_core").is_dir():
        sys.path.insert(0, str(_src))
        break

from PySide6.QtCore import QObject, QEvent, Qt, Signal, Slot
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from xbench_app.theme import stylesheet

from origin_gui_jobs import GuiServices, JobRunner
from origin_gui_theme import COLORS
from origin_job_protocol import PROTOCOL_VERSION, JobAction, OriginJobRequest
from origin_sample_labels import (
    SampleLabelsInvalid,
    SampleLabelsValid,
    is_scan_stale,
    scan_samples,
)
from origin_total_scattering import available_output

P = ParamSpec("P")

# ── XYE mode constants ────────────────────────────────────────────────────────

XYE_AXIS_MODES: Final = {
    "Auto": "auto",
    "XRD: 2theta (deg.)": "xrd",
    "ND: d spacing (Angstrom)": "nd",
}
XYE_LAYOUT_MODES: Final = {
    "Auto": "auto",
    "Standard: X / Y [/ Error]": "standard",
    "Refinement: X / Yobs / Ycalc / Ydiff": "rietveld",
}

PREVIEW_KIND_LABELS: Final = {
    "xye": "XYE Raw diffraction",
    "iq": "I(Q) Scattering intensity",
    "sq": "S(Q) Structure factor",
    "fq": "F(Q) Reduced structure function",
    "gr": "G(r) Pair distribution function",
    "fgr": "G(r) Fit results",
    "lorch.gr": "G(r) Lorch correction",
}


# ── Qt ↔ JobRunner adapters ──────────────────────────────────────────────────


class _SignalBridge(QObject):
    """Thread safe: Dispatch callable from a background thread to Qt GUI main thread."""

    dispatch = Signal(object, tuple, dict)

    def __init__(self) -> None:
        super().__init__()
        self.dispatch.connect(self._invoke)

    @Slot(object, tuple, dict)
    def _invoke(self, fn: Callable[..., None], args: tuple, kwargs: dict) -> None:
        fn(*args, **kwargs)

    def schedule(
        self, fn: Callable[P, None], *args: P.args, **kwargs: P.kwargs
    ) -> None:
        self.dispatch.emit(fn, args, kwargs)


@final
class _QtScheduler:
    """Replace ``_TkScheduler``, for ``JobRunner`` Invoke ``after(0, cb)`` when used."""

    def __init__(self, bridge: _SignalBridge) -> None:
        self._bridge = bridge

    def after(
        self,
        delay_ms: int,
        callback: Callable[P, None],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> str:
        self._bridge.schedule(callback, *args, **kwargs)
        return ""


@final
class _QtActionButton:
    """will ``JobRunner`` of ``configure(state=...)`` dispatch to Qt of setEnabled."""

    def __init__(self, button: QPushButton) -> None:
        self._button = button

    def configure(self, *, state: str) -> None:
        self._button.setEnabled(state != "disabled")




def _metadata_text(file_count: int, data_kinds: tuple) -> str:
    kind_labels = " / ".join(str(k.value).upper() for k in data_kinds)
    return f"{file_count} files · {kind_labels}"


_NAME_COL_WIDTH: Final = 180
_META_COL_WIDTH: Final = 170


@final
class _SampleRowWidget(QWidget):
    def __init__(
        self,
        source_key: str,
        detected_label: str,
        file_count: int,
        data_kinds: tuple,
        on_change: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.source_key = source_key
        self.detected_label = detected_label
        self.on_change = on_change

        outer = QVBoxLayout(self)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(2)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        outer.addLayout(row)

        lbl_name = QLabel(detected_label)
        lbl_name.setFixedWidth(_NAME_COL_WIDTH)
        lbl_name.setToolTip(detected_label)
        row.addWidget(lbl_name)

        lbl_meta = QLabel(_metadata_text(file_count, data_kinds))
        lbl_meta.setFixedWidth(_META_COL_WIDTH)
        row.addWidget(lbl_meta)

        self.edit_label = QLineEdit(detected_label)
        self.edit_label.textChanged.connect(lambda _: self._notify())
        row.addWidget(self.edit_label, 1)

        btn_restore = QPushButton("Restore defaults")
        btn_restore.clicked.connect(self._restore)
        row.addWidget(btn_restore)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet(f"color: {COLORS['text_secondary']};")
        self.status_label.setVisible(False)
        outer.addWidget(self.status_label)

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    def _restore(self) -> None:
        self.edit_label.setText(self.detected_label)

    def _notify(self) -> None:
        self.on_change()


@final
class _SampleTableWidget(QWidget):
    def __init__(self, on_change: Callable[[], None], parent: QWidget | None = None):
        super().__init__(parent)
        self.on_change = on_change
        self.scan_result = None
        self.is_stale = False
        self._validation = None
        self._rows: dict[str, _SampleRowWidget] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        for text, width in [
            ("Detected label", _NAME_COL_WIDTH),
            ("File count / Data type", _META_COL_WIDTH),
            ("Final label", 0),
        ]:
            lbl = QLabel(text)
            lbl.setStyleSheet("font-weight: bold;")
            if width:
                lbl.setFixedWidth(width)
                header.addWidget(lbl)
            else:
                header.addWidget(lbl, 1)
        header.addSpacing(QPushButton("Restore defaults").sizeHint().width() + 20)
        layout.addLayout(header)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setMinimumHeight(200)
        self._scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._body_widget = QWidget()
        self._body_layout = QVBoxLayout(self._body_widget)
        self._body_layout.setContentsMargins(0, 0, 0, 0)
        self._body_layout.setSpacing(4)
        self._body_layout.addStretch()
        self._scroll.setWidget(self._body_widget)
        layout.addWidget(self._scroll)

        self.summary_label = QLabel("Scan the data directory first.")
        self.summary_label.setStyleSheet(f"color: {COLORS['text_secondary']};")
        layout.addWidget(self.summary_label)

    @property
    def row_count(self) -> int:
        return len(self._rows)

    @property
    def can_export(self) -> bool:
        self.validate_labels()
        return (
            self.scan_result is not None
            and self.row_count > 0
            and not self.is_stale
            and isinstance(self._validation, SampleLabelsValid)
        )

    def set_scan_result(self, result) -> None:
        self.scan_result = result
        self.is_stale = False
        self._clear_rows()
        for row in result.rows:
            w = _SampleRowWidget(
                row.source_key, row.detected_label,
                row.file_count, row.data_kinds,
                self._on_label_changed, self._body_widget,
            )
            self._body_layout.insertWidget(self._body_layout.count() - 1, w)
            self._rows[row.source_key] = w
        self.validate_labels()
        self.on_change()

    def clear(self, message: str = "Scan the data directory first.") -> None:
        self.scan_result = None
        self.is_stale = False
        self._validation = None
        self._clear_rows()
        self.summary_label.setText(message)
        self.on_change()

    def mark_stale(self, *, notify: bool = True) -> None:
        if self.scan_result is None:
            return
        self.is_stale = True
        self.summary_label.setText("Data directory changed, Rescan the samples.")
        if notify:
            self.on_change()

    def validate_labels(self):
        if self.scan_result is None:
            self._validation = None
            return None
        from origin_sample_labels import validate_sample_labels

        labels = {k: r.edit_label.text() for k, r in self._rows.items()}
        self._validation = validate_sample_labels(self.scan_result, labels)
        self._render_validation()
        return self._validation

    def _clear_rows(self) -> None:
        for w in self._rows.values():
            w.setParent(None)
            w.deleteLater()
        self._rows.clear()

    def _on_label_changed(self) -> None:
        self.validate_labels()
        self.on_change()

    def _render_validation(self) -> None:
        for w in self._rows.values():
            w.set_status("")
        if self.is_stale:
            self.summary_label.setText("Data directory changed, Rescan the samples.")
            return
        v = self._validation
        if v is None:
            self.summary_label.setText("Scan the data directory first.")
            return
        for warning in v.warnings:
            for sk in warning.source_keys:
                if sk in self._rows:
                    self._rows[sk].set_status(warning.message)
        if isinstance(v, SampleLabelsInvalid):
            for err in v.errors:
                if err.source_key in self._rows:
                    self._rows[err.source_key].set_status(err.message)
            self.summary_label.setText(f"Found {len(v.errors)} label errors.")
        elif isinstance(v, SampleLabelsValid):
            if v.warnings:
                self.summary_label.setText(
                    f"Found {len(v.warnings)} duplicate label warnings, Ready to generate."
                )
            else:
                self.summary_label.setText(f"Scanned {self.row_count} base samples.")




@final
class _PreviewPaneWidget(QWidget):
    def __init__(
        self,
        set_status_fn: Callable[[str, str], None],
        log_fn: Callable[[str], None],
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._set_status = set_status_fn
        self._log = log_fn
        self._images: dict[str, Path] = {}
        self._kind_by_label: dict[str, str] = {}
        self._current_kind: str | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        layout.addWidget(QLabel("Preview categories"))
        self.combo = QComboBox()
        self.combo.currentTextChanged.connect(self._on_kind_change)
        layout.addWidget(self.combo)

        self.image_label = QLabel("No preview yet")
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setMinimumSize(300, 200)
        self.image_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.image_label.setStyleSheet(
            f"border: 1px solid {COLORS['border_default']}; "
            f"background: {COLORS['surface_elevated']}; padding: 8px;"
        )
        layout.addWidget(self.image_label, 1)

    def set_images(self, preview_images: dict[str, Path]) -> None:
        self._images = preview_images
        self.combo.blockSignals(True)
        self.combo.clear()
        if not preview_images:
            self._kind_by_label = {}
            self._current_kind = None
            self.image_label.setText("No preview yet")
            self.combo.blockSignals(False)
            return
        kinds = [k for k in PREVIEW_KIND_LABELS if k in preview_images]
        kinds.extend(sorted(set(preview_images) - set(kinds)))
        self._kind_by_label = {
            PREVIEW_KIND_LABELS.get(k, k.upper()): k for k in kinds
        }
        self.combo.addItems(list(self._kind_by_label))
        self.combo.blockSignals(False)
        self._current_kind = kinds[0]
        self._show(kinds[0])

    def _on_kind_change(self, label: str) -> None:
        kind = self._kind_by_label.get(label, "")
        if kind:
            self._show(kind)

    def _show(self, kind: str) -> None:
        self._current_kind = kind
        path = self._images.get(kind)
        if path is None or not path.exists():
            self.image_label.setText(
                f"Preview not found: {PREVIEW_KIND_LABELS.get(kind, kind)}"
            )
            self._set_status("Selected preview not found", "warning")
            return
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            self.image_label.setText(f"Cannot read preview: {path.name}")
            self._log(f"Preview read failed: {path}")
            self._set_status("Cannot read selected preview", "error")
            return
        w = max(self.image_label.width() - 16, 1)
        h = max(self.image_label.height() - 16, 1)
        self.image_label.setPixmap(
            pixmap.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )

    def resizeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._current_kind is not None:
            self._show(self._current_kind)


# ── Main window ────────────────────────────────────────────────────────────────────


@final
class OriginGuiPySide(QMainWindow):
    """Origin Total Scattering PySide6 Main window."""

    def __init__(
        self,
        job_runner: JobRunner | None = None,
        *,
        start_hidden: bool = False,
    ) -> None:
        super().__init__()
        self.setWindowTitle("Origin Total Scattering GUI")
        self.resize(1260, 820)
        self.setMinimumSize(1040, 780)

        if start_hidden:
            self.hide()

        self._bridge = _SignalBridge()
        scheduler = _QtScheduler(self._bridge)
        self.job_runner = job_runner or JobRunner(
            scheduler, self._log, self._report_job_error
        )
        self._services = GuiServices(
            submit=self.job_runner.submit,
            log=self._log,
            set_status=self._set_status,
            register_action=self.job_runner.register_action,
        )

        # ── State ─────────────────────────────────────────────────────────
        self._data_dir = str(Path.cwd())
        self._output_opju = str((Path.cwd() / "output.opju").resolve())
        self._preview_dir = str((Path.cwd() / "preview_png").resolve())

        self._build_ui()
        self._update_action_states()


    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 12, 16, 4)
        root.setSpacing(8)

        title_row = QHBoxLayout()
        title_lbl = QLabel("Origin Total Scattering")
        title_lbl.setStyleSheet("font-size: 18pt; font-weight: bold;")
        title_row.addWidget(title_lbl)
        subtitle = QLabel("PDF Data preview, Origin project export and pixel verification")
        subtitle.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 9pt;")
        title_row.addWidget(subtitle)
        title_row.addStretch()
        root.addLayout(title_row)

        # ── Step 1: Data directory ──────────────────────────────────────────────
        step1 = QWidget()
        s1 = QVBoxLayout(step1)
        s1.setContentsMargins(0, 0, 0, 0)
        s1.setSpacing(4)
        s1.addWidget(QLabel("1. Choose data directory"))
        row1 = QHBoxLayout()
        row1.setSpacing(4)
        self._data_dir_edit = QLineEdit(self._data_dir)
        self._data_dir_edit.textChanged.connect(lambda _: self._on_data_dir_changed())
        row1.addWidget(self._data_dir_edit, 1)
        btn_browse_data = QPushButton("Select")
        btn_browse_data.clicked.connect(self._choose_data_dir)
        row1.addWidget(btn_browse_data)
        self._scan_button = QPushButton("Scan samples")
        self._scan_button.clicked.connect(self._scan_samples)
        row1.addWidget(self._scan_button)
        self._services.register_action(_QtActionButton(self._scan_button))
        s1.addLayout(row1)
        root.addWidget(step1)

        root.addWidget(QLabel("2. Confirm sample labels"))
        self._sample_table = _SampleTableWidget(self._update_action_states)
        root.addWidget(self._sample_table, 3)

        # ── Step 3: Output path ──────────────────────────────────────────────
        step3 = QWidget()
        s3 = QVBoxLayout(step3)
        s3.setContentsMargins(0, 0, 0, 0)
        s3.setSpacing(4)
        s3.addWidget(QLabel("3. Output path"))
        row3 = QHBoxLayout()
        row3.setSpacing(4)
        self._output_edit = QLineEdit(self._output_opju)
        row3.addWidget(self._output_edit, 1)
        btn_browse_out = QPushButton("Select")
        btn_browse_out.clicked.connect(self._choose_output_opju)
        row3.addWidget(btn_browse_out)
        self._export_button = QPushButton("Create Origin project")
        self._export_button.clicked.connect(self._run_export)
        row3.addWidget(self._export_button)
        self._services.register_action(_QtActionButton(self._export_button))
        s3.addLayout(row3)
        root.addWidget(step3)

        # ── Advanced settings ──────────────────────────────────────────────────────
        advanced = QGroupBox("Advanced settings")
        adv = QVBoxLayout(advanced)

        opt_row = QHBoxLayout()
        opt_row.addWidget(QLabel("XYE horizontal axis"))
        self._axis_combo = QComboBox()
        self._axis_combo.addItems(list(XYE_AXIS_MODES))
        opt_row.addWidget(self._axis_combo)
        opt_row.addSpacing(16)
        opt_row.addWidget(QLabel("XYE column layout"))
        self._layout_combo = QComboBox()
        self._layout_combo.addItems(list(XYE_LAYOUT_MODES))
        opt_row.addWidget(self._layout_combo)
        opt_row.addStretch()
        adv.addLayout(opt_row)

        prev_row = QHBoxLayout()
        prev_row.addWidget(QLabel("Preview directory"))
        self._preview_dir_edit = QLineEdit(self._preview_dir)
        prev_row.addWidget(self._preview_dir_edit, 1)
        btn_browse_prev = QPushButton("Select")
        btn_browse_prev.clicked.connect(self._choose_preview_dir)
        prev_row.addWidget(btn_browse_prev)
        adv.addLayout(prev_row)

        action_row = QHBoxLayout()
        for text, slot in (("Generate preview", self._run_preview), ("Compare preview and export", self._run_verify)):
            btn = QPushButton(text)
            btn.clicked.connect(slot)
            action_row.addWidget(btn)
            self._services.register_action(_QtActionButton(btn))
        action_row.addStretch()
        adv.addLayout(action_row)

        self._preview_pane = _PreviewPaneWidget(
            self._set_status, self._log
        )
        adv.addWidget(self._preview_pane, 1)
        root.addWidget(advanced, 2)

        log_group = QWidget()
        log_layout = QVBoxLayout(log_group)
        log_layout.setContentsMargins(0, 0, 0, 0)
        log_layout.setSpacing(4)
        log_layout.addWidget(QLabel("Run log"))
        self._log_text = QPlainTextEdit()
        self._log_text.setReadOnly(True)
        self._log_text.setMaximumBlockCount(5000)
        self._log_text.setStyleSheet(
            f"background: {COLORS['surface_inset']}; "
            f"font-family: Consolas, 'Courier New', monospace; font-size: 9pt;"
        )
        self._log_text.setMinimumHeight(80)
        log_layout.addWidget(self._log_text)
        root.addWidget(log_group)

        # ── Status bar ────────────────────────────────────────────────────────
        self._status_bar = QStatusBar()
        self.setStatusBar(self._status_bar)
        self._status_bar.showMessage("Ready")


    def _choose_data_dir(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self, "Choose data directory", self._data_dir_edit.text() or str(Path.cwd())
        )
        if selected:
            self._data_dir_edit.setText(selected)

    def _choose_output_opju(self) -> None:
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Save Origin Project",
            self._output_edit.text(),
            "Origin Project (*.opju)",
        )
        if selected:
            self._output_edit.setText(selected)

    def _choose_preview_dir(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self,
            "Choose preview directory",
            self._preview_dir_edit.text() or str(Path.cwd()),
        )
        if selected:
            self._preview_dir_edit.setText(selected)


    def _axis(self) -> Literal["auto", "xrd", "nd"]:
        return XYE_AXIS_MODES[self._axis_combo.currentText()]

    def _layout(self) -> Literal["auto", "standard", "rietveld"]:
        return XYE_LAYOUT_MODES[self._layout_combo.currentText()]


    def _scan_samples(self) -> None:
        data_dir = Path(self._data_dir_edit.text()).resolve()
        try:
            result = scan_samples(data_dir)
        except (NotADirectoryError, OSError) as error:
            self._sample_table.clear(f"Scan failed: {error}")
            self._log(f"Scan failed: {error}")
            self._set_status("Scan failed", "error")
            return
        self._sample_table.set_scan_result(result)
        if result.rows:
            self._log(f"Scan complete: {data_dir} ({len(result.rows)} base samples)")
            self._set_status(
                f"Scan complete: {len(result.rows)} base samples", "success"
            )
            return
        self._log(f"No supported data found: {data_dir}")
        self._set_status("No supported data files found", "warning")

    def _run_preview(self) -> None:
        labels = self._validated_labels()
        if labels is None:
            return
        request = self._make_request(JobAction.PREVIEW, labels)
        if request is None:
            return
        self._log(f"Submit preview: {request.data_dir}")
        self._set_status("Generating preview…", "working")
        self._services.submit(
            request, lambda: self._set_status("Preview complete", "success")
        )

    def _run_export(self) -> None:
        labels = self._validated_labels()
        if labels is None:
            return
        requested = Path(self._output_edit.text()).resolve()
        output = available_output(requested)
        self._output_edit.setText(str(output))
        if output != requested:
            self._log(f"Output file already exists, Using: {output}")
        request = self._make_request(JobAction.EXPORT, labels)
        if request is None:
            return
        self._log(
            f"Submit export Origin project job: root={request.data_dir}, "
            f"output={request.output_opju}"
        )
        self._set_status("Generating Origin Project…", "working")
        self._services.submit(
            request, lambda: self._set_status("Export complete", "success")
        )

    def _run_verify(self) -> None:
        labels = self._validated_labels()
        if labels is None:
            return
        request = self._make_request(JobAction.VERIFY, labels)
        if request is None:
            return
        self._log(f"Submit preview comparison: {request.data_dir}")
        self._set_status("Comparing preview with export in isolation…", "working")
        self._services.submit(
            request, lambda: self._set_status("Comparison complete", "success")
        )

    def _validated_labels(self) -> dict[str, str] | None:
        result = self._sample_table.scan_result
        if result is None:
            self._sample_table.validate_labels()
            self._set_status("Scan samples first", "warning")
            return None
        if is_scan_stale(result, Path(self._data_dir_edit.text())):
            self._sample_table.mark_stale()
            self._set_status("Data directory changed, Scan again", "warning")
            return None
        validation = self._sample_table.validate_labels()
        if not isinstance(validation, SampleLabelsValid):
            self._update_action_states()
            self._set_status("Correct the sample labels", "error")
            return None
        for w in validation.warnings:
            self._log(w.message)
        return dict(validation.label_mapping)

    def _make_request(
        self, action: JobAction, labels: dict[str, str]
    ) -> OriginJobRequest | None:
        return OriginJobRequest(
            version=PROTOCOL_VERSION,
            job_id=uuid4().hex,
            action=action,
            data_dir=Path(self._data_dir_edit.text()).resolve(),
            output_opju=Path(self._output_edit.text()).resolve(),
            preview_dir=Path(self._preview_dir_edit.text()).resolve(),
            xye_axis=self._axis(),
            xye_layout=self._layout(),
            sample_labels=labels,
        )


    def _on_data_dir_changed(self) -> None:
        self._sample_table.mark_stale()
        self._update_action_states()

    def _update_action_states(self) -> None:
        self._refresh_scan_stale()
        self._export_button.setEnabled(self._sample_table.can_export)

    def _refresh_scan_stale(self) -> None:
        result = self._sample_table.scan_result
        if result is None or self._sample_table.is_stale:
            return
        if is_scan_stale(result, Path(self._data_dir_edit.text())):
            self._sample_table.mark_stale(notify=False)


    @property
    def worker_busy(self) -> bool:
        return self.job_runner.busy

    def _log(self, text: str) -> None:
        self._log_text.appendPlainText(text)

    _STATUS_COLORS: Final = {
        "ready": COLORS["text_secondary"],
        "working": COLORS["focus"],
        "success": COLORS["status_success"],
        "warning": COLORS["status_warning"],
        "error": COLORS["status_error"],
    }

    def _set_status(self, text: str, kind: str = "ready") -> None:
        color = self._STATUS_COLORS.get(kind, COLORS["text_secondary"])
        self._status_bar.showMessage(text)
        self._status_bar.setStyleSheet(f"color: {color};")

    def _report_job_error(self, title: str, message: str, details: str) -> None:
        self._log(f"{title}: {message}")
        self._log(details)
        self._set_status(title, "error")

    # ── Window closed ──────────────────────────────────────────────────────────

    def closeEvent(self, event: QEvent) -> None:  # noqa: N802
        if self.job_runner.busy:
            self._log("A task is still running: Wait for the current Origin job to finish before closing the window.")
            self._set_status("A task is still running", "warning")
            event.ignore()
            return
        self.job_runner.close()
        event.accept()


# ── Entry point ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyleSheet(stylesheet())
    window = OriginGuiPySide()
    window.show()
    sys.exit(app.exec())
