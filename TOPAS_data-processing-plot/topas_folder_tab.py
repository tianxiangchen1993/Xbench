from __future__ import annotations

# ponytail: keep candidate scanning and export callbacks together until the table
# moves to a model/view implementation; then split the data model from actions.  # noqa: SIZE_OK

from collections.abc import Sequence, Sized
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import topas_multiphase_core as core
from topas_folder_discovery import DuplicateState, PhaseFile, RefinementCandidate


STATUS_COLORS = {
    "complete": QColor("#237A3B"),
    "incomplete": QColor("#A85D00"),
    "duplicate": QColor("#6857A6"),
    "recommended": QColor("#2457C5"),
    "empty": QColor("#667085"),
    "error": QColor("#B42318"),
}


def _scan_folder(root: Path):
    from topas_folder_discovery import scan_folder

    return scan_folder(root)


def _export_batch(
    root: Path,
    candidates: Sequence[RefinementCandidate],
    destination: Path,
) -> Sized:
    from topas_batch import export_batch

    return export_batch(candidates, root, destination)


def _export_batch_merged(
    root: Path,
    candidates: Sequence[RefinementCandidate],
    destination: Path,
) -> Sized:
    from topas_batch import export_batch_merged

    return export_batch_merged(candidates, root, destination)


def _export_batch_originpro(
    root: Path,
    candidates: Sequence[RefinementCandidate],
    destination: Path,
) -> Sized:
    from topas_batch import export_batch_originpro

    return export_batch_originpro(candidates, root, destination)


def _generate_report(
    root: Path,
    destination: Path,
    candidates: Sequence[RefinementCandidate] | None = None,
) -> tuple[object, tuple[Path, ...]]:
    """Build one report and write its machine-readable and rendered artifacts."""
    from topas_report_renderer import render_report_excel, render_report_pdf
    from topas_report_service import build_report, write_report_artifacts

    document = build_report(root, candidates=candidates)
    json_path, diagnostics_path = write_report_artifacts(document, destination)
    pdf_path = render_report_pdf(document, destination / "Rietveld_Report.pdf")
    xlsx_path = render_report_excel(document, destination / "Rietveld_Report.xlsx")
    return document, (json_path, diagnostics_path, pdf_path, xlsx_path)


def _safe_report_component(value: str, fallback: str) -> str:
    """Keep candidate metadata from escaping the batch destination."""
    text = "".join(character if character.isalnum() or character in "._-" else "_" for character in value)
    return text.strip("._") or fallback


class FolderScanTab(QWidget):
    def __init__(self, main_window) -> None:
        super().__init__()
        self.main_window = main_window
        self.scan_result = None
        self.candidates: tuple[RefinementCandidate, ...] = ()
        self._build_ui()
        self._update_actions()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        root_row = QHBoxLayout()
        self.root_edit = QLineEdit()
        self.root_edit.setPlaceholderText("Folder containing TOPAS results")
        self.root_edit.textChanged.connect(self._update_root_tooltip)
        self.root_edit.textChanged.connect(self.main_window._sync_action_state)
        browse = QPushButton("Choose root")
        browse.clicked.connect(self.choose_root)
        self.scan_button = QPushButton("Scan")
        self.scan_button.clicked.connect(self.scan)
        root_row.addWidget(QLabel("Root"))
        root_row.addWidget(self.root_edit, 1)
        root_row.addWidget(browse)
        root_row.addWidget(self.scan_button)
        layout.addLayout(root_row)

        self.summary = QLabel("Not scanned yet.")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(
            [
                "Select",
                "Recommended",
                "Sample",
                "Method",
                "Variant",
                "Status",
                "Phases",
                "Duplicate",
                "INP path",
            ]
        )
        self.table.setToolTip("Select a row to inspect or load its refinement files.")
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.itemChanged.connect(self._update_actions)
        self.table.itemSelectionChanged.connect(self._update_actions)
        header = self.table.horizontalHeader()
        column_widths = {
            0: 64,
            1: 112,
            2: 104,
            3: 80,
            4: 144,
            5: 96,
            6: 72,
            7: 96,
        }
        for column, width in column_widths.items():
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            header.resizeSection(column, width)
        header.setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        for column in range(self.table.columnCount()):
            item = self.table.horizontalHeaderItem(column)
            if item is not None:
                item.setToolTip(item.text())
        self.table.setColumnHidden(8, False)
        layout.addWidget(self.table, 1)

        actions = QGridLayout()
        actions.setHorizontalSpacing(6)
        actions.setVerticalSpacing(6)
        self.select_button = QPushButton("Select recommended")
        self.select_button.clicked.connect(self.select_recommended)
        self.load_button = QPushButton("Load selected")
        self.load_button.setProperty("role", "primary")
        self.load_button.clicked.connect(self.load_selected)
        self.batch_button = QPushButton("Batch export CSV")
        self.batch_button.clicked.connect(self.batch_export)
        self.batch_merged_button = QPushButton("Batch export merged CSV")
        self.batch_merged_button.clicked.connect(self.batch_export_merged)
        self.batch_originpro_button = QPushButton("Batch export OriginPro")
        self.batch_originpro_button.setToolTip(
            "Export all selected candidates into one OriginPro project file"
        )
        self.batch_originpro_button.clicked.connect(self.batch_export_originpro)
        self.generate_report_button = QPushButton("Generate report")
        self.generate_report_button.clicked.connect(self.generate_report)
        self.batch_report_button = QPushButton("Batch generate reports")
        self.batch_report_button.clicked.connect(self.batch_generate_reports)
        action_buttons = (
            self.select_button,
            self.load_button,
            self.batch_button,
            self.batch_merged_button,
            self.batch_originpro_button,
            self.generate_report_button,
            self.batch_report_button,
        )
        for index, button in enumerate(action_buttons):
            button.setMinimumWidth(button.sizeHint().width())
            row, column = divmod(index, 3)
            actions.addWidget(button, row, column)
        for column in range(3):
            actions.setColumnStretch(column, 1)
        layout.addLayout(actions)

        self._update_root_tooltip(self.root_edit.text())

    def _update_root_tooltip(self, text: str) -> None:
        """Keep the complete root path available when the field is elided."""
        self.root_edit.setToolTip(text.strip() or "Folder containing TOPAS results")

    def _resolve_batch_destination(self, root: Path, requested_text: str, label: str) -> Path:
        """Avoid exporting into the scanned source tree.

        When the requested folder lives inside the scanned root, fall back to a
        sibling directory outside the root so batch export can continue without
        touching the source data tree.
        """
        requested = Path(requested_text).expanduser()
        destination = requested.resolve()
        if destination != root and not destination.is_relative_to(root):
            return destination

        fallback_name = requested.name or f"{root.name}_exports"
        fallback = root.parent / fallback_name
        fallback.mkdir(parents=True, exist_ok=True)
        self._set_summary(
            f"{label} destination was inside the scanned source root; using {fallback}",
            "complete",
        )
        QMessageBox.information(
            self,
            label,
            "The chosen destination is inside the scanned source root.\n"
            f"Using this sibling folder instead:\n{fallback}",
        )
        return fallback

    def choose_root(self) -> None:
        try:
            path = QFileDialog.getExistingDirectory(self, "Select TOPAS result root", self.root_edit.text())
            if path:
                self.root_edit.setText(path)
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self._set_summary(f"Choose root failed: {exc}", "error")

    def scan(self) -> None:
        root = Path(self.root_edit.text().strip())
        try:
            if not root.is_dir():
                self._set_summary(f"Invalid folder: {root}", "error")
                self._set_candidates(())
                return
            result = _scan_folder(root)
            self.scan_result = result
            self._set_candidates(result.candidates)
            if result.candidates:
                complete = sum(1 for item in result.candidates if item.is_complete)
                recommended = sum(1 for item in result.candidates if item.is_recommended)
                self._set_summary(
                    f"{len(result.candidates)} candidates | {complete} complete | "
                    f"{recommended} recommended | OUT {len(result.out_files)} | "
                    f"raw {len(result.raw_files)} | CIF {len(result.cif_files)} | "
                    f"Summary {len(result.summary_files)}",
                    "complete",
                )
            else:
                self._set_summary("Scan completed: empty (0 candidates).", "empty")
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self._set_summary(f"Scan failed for {root}: {exc}", "error")
            self._set_candidates(())

    def select_recommended(self) -> None:
        try:
            self.table.blockSignals(True)
            for row, item in enumerate(self.candidates):
                check = self.table.item(row, 0)
                check.setCheckState(
                    Qt.CheckState.Checked
                    if item.is_recommended and self._is_batchable(item)
                    else Qt.CheckState.Unchecked
                )
            self.table.blockSignals(False)
            self._update_actions()
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.table.blockSignals(False)
            self._set_summary(f"Select recommended failed: {exc}", "error")

    def load_selected(self) -> None:
        try:
            rows = self._selected_rows()
            if len(rows) != 1:
                self._update_actions()
                return
            candidate = self.candidates[rows[0]]
            self._load_candidate(candidate)
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self._set_summary(f"Load selected failed: {exc}", "error")

    def batch_export(self) -> None:
        if self.scan_result is None:
            return
        candidates = self._checked_batchable_candidates()
        if not candidates:
            self._update_actions()
            return
        destination_text = QFileDialog.getExistingDirectory(
            self, "Select batch CSV destination", str(self.scan_result.root.parent)
        )
        if not destination_text:
            return
        destination = self._resolve_batch_destination(
            self.scan_result.root, destination_text, "Batch export CSV"
        )
        try:
            results = _export_batch(self.scan_result.root, candidates, destination)
        except (OSError, ImportError, AttributeError, ValueError) as exc:
            self._set_summary(f"Batch export failed: {exc}", "error")
            return
        QMessageBox.information(self, "Batch export CSV", self._batch_summary(results))

    def batch_export_merged(self) -> None:
        if self.scan_result is None:
            return
        candidates = self._checked_batchable_candidates()
        if not candidates:
            self._update_actions()
            return
        destination_text = QFileDialog.getExistingDirectory(
            self, "Select merged CSV destination", str(self.scan_result.root.parent)
        )
        if not destination_text:
            return
        destination = self._resolve_batch_destination(
            self.scan_result.root, destination_text, "Batch export merged CSV"
        )
        try:
            results = _export_batch_merged(
                self.scan_result.root, candidates, destination
            )
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self._set_summary(f"Batch merged export failed: {exc}", "error")
            return
        QMessageBox.information(
            self, "Batch export merged CSV", self._batch_summary(results)
        )

    def batch_export_originpro(self) -> None:
        if self.scan_result is None:
            return
        candidates = self._checked_batchable_candidates()
        if not candidates:
            self._update_actions()
            return
        destination_text = QFileDialog.getExistingDirectory(
            self,
            "Select OriginPro export destination",
            str(self.scan_result.root.parent),
        )
        if not destination_text:
            return
        destination = self._resolve_batch_destination(
            self.scan_result.root, destination_text, "Batch export OriginPro"
        )
        try:
            results = _export_batch_originpro(
                self.scan_result.root,
                candidates,
                destination,
            )
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self._set_summary(f"Batch OriginPro export failed: {exc}", "error")
            return
        QMessageBox.information(
            self,
            "Batch export OriginPro",
            self._batch_summary(results),
        )

    def generate_report(self) -> None:
        """Generate one report for all recommended candidates in the scanned root."""
        if self.scan_result is None or not any(
            candidate.is_recommended and self._is_batchable(candidate)
            for candidate in self.candidates
        ):
            self._update_actions()
            return
        destination_text = QFileDialog.getExistingDirectory(
            self,
            "Select report destination",
            str(self.scan_result.root / "01_Report"),
        )
        if not destination_text:
            return
        try:
            document, paths = _generate_report(
                self.scan_result.root,
                Path(destination_text),
            )
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self._set_summary(f"Report generation failed: {exc}", "error")
            return
        for path in paths:
            self.main_window.write_log(f"[REPORT] {path}")
        self._set_summary(
            f"Report generated: {len(document.methods)} methods | {destination_text}",
            "complete",
        )
        QMessageBox.information(
            self,
            "Report generated",
            "\n".join(str(path) for path in paths),
        )

    def batch_generate_reports(self) -> None:
        """Generate one report directory for each checked candidate."""
        if self.scan_result is None:
            return
        candidates = self._checked_batchable_candidates()
        if not candidates:
            self._update_actions()
            return
        destination_text = QFileDialog.getExistingDirectory(
            self,
            "Select batch report destination",
            str(self.scan_result.root / "01_Report"),
        )
        if not destination_text:
            return

        destination = Path(destination_text)
        successes = 0
        failures: list[str] = []
        for candidate in candidates:
            sample = _safe_report_component(
                candidate.sample or candidate.profile_inp.stem,
                "sample",
            )
            method = _safe_report_component(candidate.method.value, "method")
            variant = _safe_report_component(
                candidate.variant or candidate.profile_inp.stem,
                "variant",
            )
            target = destination / sample / method / variant
            try:
                _document, paths = _generate_report(
                    self.scan_result.root,
                    target,
                    candidates=(candidate,),
                )
            except Exception as exc:  # noqa: BLE001 - isolate one candidate
                failures.append(f"{candidate.relative_inp}: {exc}")
                self.main_window.write_log(
                    f"[REPORT][ERROR] {candidate.relative_inp}: {exc}"
                )
                continue
            successes += 1
            self.main_window.write_log(
                f"[REPORT] {candidate.relative_inp} -> {paths[-2]} / {paths[-1]}"
            )

        message = f"Batch reports generated: {successes}/{len(candidates)}"
        if failures:
            message += "\n" + "\n".join(failures)
            self._set_summary(message, "error")
        else:
            self._set_summary(message, "complete")
        QMessageBox.information(self, "Batch generate reports", message)

    def _set_candidates(self, candidates: tuple[RefinementCandidate, ...]) -> None:
        self.candidates = candidates
        self.table.blockSignals(True)
        self.table.setRowCount(len(candidates))
        for row, candidate in enumerate(candidates):
            self._populate_row(row, candidate)
        self.table.blockSignals(False)
        self._update_actions()

    def _populate_row(self, row: int, candidate: RefinementCandidate) -> None:
        status = self._status_text(candidate)
        status_display = {"complete": "OK", "incomplete": "incomplete", "duplicate": "duplicate"}[status]
        duplicate_display = {
            "unique": "unique",
            "canonical": "canon.",
            "duplicate": "dup",
        }[candidate.duplicate_state.value]
        values = [
            "",
            "yes" if candidate.is_recommended else "",
            candidate.sample or "",
            candidate.method.value,
            candidate.variant,
            status_display,
            f"{sum(1 for item in candidate.phase_files if item.exists)}/{len(candidate.phase_files)}",
            duplicate_display,
            candidate.relative_inp.as_posix(),
        ]
        tooltip = self._tooltip(candidate)
        for col, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setToolTip(tooltip)
            item.setForeground(STATUS_COLORS[self._color_key(candidate)])
            if col == 0:
                flags = Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable
                if self._is_batchable(candidate):
                    flags |= Qt.ItemFlag.ItemIsEnabled
                item.setFlags(flags)
                checked = candidate.is_recommended and self._is_batchable(candidate)
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            else:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, col, item)

    def _load_candidate(self, candidate: RefinementCandidate) -> None:
        self.main_window.inp_path = candidate.profile_inp
        self.main_window.inp_edit.setText(str(candidate.profile_inp))
        self.main_window.output_dir_edit.setText(str(candidate.profile_inp.parent))
        self.main_window.xy_edit.setText(str(candidate.x_yobs))
        self.main_window.fit_edit.setText(str(candidate.fit))
        self.main_window.sample_edit.setText(candidate.sample or candidate.profile_inp.stem)
        self.main_window.axis_kind = core.detect_axis_kind(
            candidate.profile_inp,
            candidate.method.value,
        )
        self.main_window.phases = core.parse_inp_phases(candidate.profile_inp)
        self.main_window.hkl_files = {
            phase.phase_name: self._phase_path(candidate, phase)
            for phase in candidate.phase_files
            if phase.exists
        }
        self.main_window.populate_phase_table()
        for phase_name, path in self.main_window.hkl_files.items():
            self.main_window.write_log(f"[HKL] Candidate file loaded: {phase_name} -> {path}")
        self.main_window.show_workflow("analyze")
        self.main_window.write_log(f"[OK] Folder candidate loaded: {candidate.relative_inp}")
        self.main_window.load_and_clean()

    def _checked_batchable_candidates(self) -> tuple[RefinementCandidate, ...]:
        return tuple(
            candidate
            for row, candidate in enumerate(self.candidates)
            if self._is_batchable(candidate)
            and self.table.item(row, 0).checkState() is Qt.CheckState.Checked
        )

    def _selected_rows(self) -> list[int]:
        return [index.row() for index in self.table.selectionModel().selectedRows()]

    def _update_actions(self, changed_item: QTableWidgetItem | None = None) -> None:
        del changed_item
        self.load_button.setEnabled(len(self._selected_rows()) == 1)
        batchable = bool(self._checked_batchable_candidates())
        self.batch_button.setEnabled(batchable)
        self.batch_merged_button.setEnabled(batchable)
        self.batch_originpro_button.setEnabled(batchable)
        self.generate_report_button.setEnabled(
            self.scan_result is not None
            and any(
                candidate.is_recommended and self._is_batchable(candidate)
                for candidate in self.candidates
            )
        )
        self.batch_report_button.setEnabled(batchable)
        self.select_button.setEnabled(bool(self.candidates))

    def _set_summary(self, text: str, color_key: str) -> None:
        self.summary.setText(text)
        self.summary.setStyleSheet(f"color: {STATUS_COLORS[color_key].name()};")

    def _status_text(self, candidate: RefinementCandidate) -> str:
        if not candidate.is_complete:
            return "incomplete"
        if candidate.duplicate_state is DuplicateState.DUPLICATE:
            return "duplicate"
        return "complete"

    def _color_key(self, candidate: RefinementCandidate) -> str:
        if candidate.is_recommended:
            return "recommended"
        return self._status_text(candidate)

    def _tooltip(self, candidate: RefinementCandidate) -> str:
        path = candidate.root / candidate.relative_inp
        phase_count = sum(1 for item in candidate.phase_files if item.exists)
        details = [
            f"Sample: {candidate.sample or '-'}",
            f"Method: {candidate.method.value}",
            f"Variant: {candidate.variant}",
            f"Phases: {phase_count}/{len(candidate.phase_files)}",
            f"Duplicate: {candidate.duplicate_state.value}",
            f"INP: {path}",
        ]
        if candidate.completeness_issues:
            details.insert(
                0,
                "Issues: " + ", ".join(issue.value for issue in candidate.completeness_issues),
            )
        elif candidate.duplicate_state is DuplicateState.DUPLICATE:
            details.insert(0, f"Duplicate of {candidate.canonical_relative_inp}")
        elif candidate.is_recommended:
            details.insert(0, "Recommended canonical result")
        else:
            details.insert(0, "Complete candidate")
        return "\n".join(details)

    def _is_batchable(self, candidate: RefinementCandidate) -> bool:
        return candidate.is_complete and candidate.duplicate_state is not DuplicateState.DUPLICATE

    def _phase_path(self, candidate: RefinementCandidate, phase: PhaseFile) -> Path:
        path = phase.relative_path
        return path if path.is_absolute() else candidate.root / path

    def _batch_summary(self, results: Sized) -> str:
        return f"Batch export completed for {len(results)} selected candidates."
