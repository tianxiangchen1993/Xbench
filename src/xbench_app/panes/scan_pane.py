"""Step 1 — point at a folder, see exactly what XBench found.

The rule inherited from ``topas_folder_discovery`` is kept visible here:
nothing incomplete or duplicated is hidden to make the list look tidy.  Issues
are shown as text next to the sample they belong to, and the user decides.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from xbench_core.discovery import Inventory, IssueCode
from xbench_core.naming import SampleIdentityTable, parse_identity_mapping

__all__ = ["ScanPane", "ISSUE_TEXT"]

#: Full words, never abbreviations — dense rows are hard enough to scan.
ISSUE_TEXT: dict[IssueCode, str] = {
    IssueCode.MISSING_QMAX: "Missing Q_max (Cannot annotate 2π/Q_max Resolution limit)",
    IssueCode.NO_DATASETS: "No data files",
    IssueCode.DUPLICATE_NAME: "Duplicate file names",
    IssueCode.MIXED_TECHNIQUES: "Multiple techniques —— Check the sample assignment",
    IssueCode.FGR_WITHOUT_OBSERVED: "Fit found without matching measurements G(r)",
}


class ScanPane(QWidget):
    """Folder picker, sample tree, and the editable identity mapping."""

    scan_requested = Signal(Path, object)   # (root, SampleIdentityTable)
    filter_changed = Signal(str)            # workbench key, or "" for all

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._inventory: Inventory | None = None
        self._build()

    # ---- construction ---------------------------------------------------

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        layout.addWidget(_title("① Choose data directory"))
        layout.addLayout(self._folder_row())
        layout.addLayout(self._filter_row())

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)
        left_layout.addWidget(_title("② Detected data"))
        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Sample / File", "Technique", "Type", "Q_max / Phase"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setColumnWidth(0, 340)
        left_layout.addWidget(self.tree, 1)
        self.summary_label = QLabel("No scan yet")
        self.summary_label.setObjectName("Hint")
        left_layout.addWidget(self.summary_label)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)
        right_layout.addWidget(_title("③ Sample ID mapping (Optional)"))
        hint = QLabel(
            "One entry per line <code>Source name=Target name</code>.Techniques use different sample names, "
            "Map aliases to one sample —— for cross-technique analysis."
        )
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        right_layout.addWidget(hint)
        self.identity_edit = QPlainTextEdit()
        self.identity_edit.setPlaceholderText(
            "# Lines starting with # are comments\nFePtO-260=Sample A\nLi100=Li 1.00"
        )
        right_layout.addWidget(self.identity_edit, 1)
        self.identity_status = QLabel("")
        self.identity_status.setWordWrap(True)
        right_layout.addWidget(self.identity_status)
        splitter.addWidget(right)

        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)

        self.identity_edit.textChanged.connect(self._validate_identity)
        # The folder field feeds the same enable rule, and used not to be
        # connected to it: typing into the identity box with an empty folder
        # disabled Scan, and then filling the folder in left it disabled with
        # nothing on screen explaining why.
        self.folder_edit.textChanged.connect(lambda _: self._refresh_scan_enabled())
        self._refresh_scan_enabled()

    def _filter_row(self) -> QHBoxLayout:
        """Show one technique at a time without re-walking the folder."""
        from xbench_app.technique_window import WORKBENCHES

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel("Filter"))
        self.filter_combo = QComboBox()
        self.filter_combo.addItem("All techniques", "")
        for spec in WORKBENCHES:
            self.filter_combo.addItem(spec.subtitle, spec.key)
        self.filter_combo.currentIndexChanged.connect(
            lambda _: self.filter_changed.emit(self.filter_combo.currentData() or "")
        )
        row.addWidget(self.filter_combo)
        hint = QLabel("Filtering uses the current scan, Only the view changes")
        hint.setObjectName("Hint")
        row.addWidget(hint)
        row.addStretch(1)
        return row

    def _folder_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel("Data directory"))
        self.folder_edit = QLineEdit()
        self.folder_edit.setPlaceholderText("Choose a directory containing .gr / .xye / .nor / TOPAS exports")
        row.addWidget(self.folder_edit, 1)
        self.browse_button = QPushButton("Browse…")
        self.browse_button.clicked.connect(self._browse)
        row.addWidget(self.browse_button)
        self.scan_button = QPushButton("Scan")
        self.scan_button.setProperty("primary", True)
        self.scan_button.clicked.connect(self._emit_scan)
        row.addWidget(self.scan_button)
        return row

    # ---- behaviour ------------------------------------------------------

    def _browse(self) -> None:  # pragma: no cover - needs a real dialog
        chosen = QFileDialog.getExistingDirectory(self, "Choose data directory")
        if chosen:
            self.folder_edit.setText(chosen)

    def identity_table(self) -> SampleIdentityTable | None:
        """The parsed mapping, or ``None`` when the text is invalid."""
        text = self.identity_edit.toPlainText()
        if not text.strip():
            return SampleIdentityTable()
        try:
            return parse_identity_mapping(text)
        except ValueError:
            return None

    def _validate_identity(self) -> None:
        text = self.identity_edit.toPlainText()
        if not text.strip():
            self.identity_status.setText("")
            self.identity_status.setProperty("state", "neutral")
        else:
            try:
                table = parse_identity_mapping(text)
            except ValueError as exc:
                self.identity_status.setText(f"Invalid mapping: {exc}")
                self.identity_status.setProperty("state", "error")
            else:
                self.identity_status.setText(f"Parsed {len(table)} mappings")
                self.identity_status.setProperty("state", "success")
        _restyle(self.identity_status)
        self._refresh_scan_enabled()

    def _refresh_scan_enabled(self) -> None:
        has_folder = bool(self.folder_edit.text().strip())
        mapping_ok = self.identity_table() is not None
        self.scan_button.setEnabled(has_folder and mapping_ok)
        # A greyed-out primary action must say what would ungrey it.
        if not has_folder:
            self.scan_button.setToolTip("Enter or select a data folder first")
        elif not mapping_ok:
            self.scan_button.setToolTip("Invalid sample mapping, Correct the mapping on the right")
        else:
            self.scan_button.setToolTip("")

    def _emit_scan(self) -> None:
        root = Path(self.folder_edit.text().strip())
        table = self.identity_table()
        if table is None:
            return
        self.scan_requested.emit(root, table)

    def set_busy(self, busy: bool) -> None:
        for widget in (
            self.browse_button,
            self.scan_button,
            self.identity_edit,
            self.filter_combo,
        ):
            widget.setEnabled(not busy)
        if not busy:
            self._refresh_scan_enabled()

    # ---- results --------------------------------------------------------

    def show_inventory(self, inventory: Inventory) -> None:
        """Fill the tree.  Issues are shown, never filtered away."""
        self._inventory = inventory
        self.tree.clear()

        for sample_id in inventory.sample_ids:
            group = inventory.groups[sample_id]
            techniques = " / ".join(str(t) for t in group.techniques)
            parent = QTreeWidgetItem(
                [sample_id, techniques, f"{len(group.files)} files", ""]
            )
            if group.qmax_values:
                parent.setText(3, "Q_max " + ", ".join(f"{q:g}" for q in group.qmax_values))
            if group.phases:
                existing = parent.text(3)
                phases = "Phase " + ", ".join(group.phases)
                parent.setText(3, f"{existing} {phases}" if existing else phases)

            for issue in group.issues:
                note = QTreeWidgetItem([f"⚠ {ISSUE_TEXT.get(issue, str(issue))}", "", "", ""])
                note.setFirstColumnSpanned(True)
                parent.addChild(note)

            for found in group.files:
                detail = f"{found.qmax:g}" if found.qmax is not None else ""
                if found.phase:
                    detail = f"{detail} {found.phase}".strip()
                child = QTreeWidgetItem(
                    [found.path.name, str(found.technique), str(found.kind), detail]
                )
                child.setToolTip(0, str(found.path))
                parent.addChild(child)
            self.tree.addTopLevelItem(parent)
            parent.setExpanded(True)

        multi = len(inventory.multi_technique_groups())
        parts = [
            f"{inventory.n_files} data files",
            f"{len(inventory.groups)} samples",
            f"{len(inventory.unrecognised)} unrecognized files",
        ]
        if multi:
            parts.append(f"{multi} samples with multiple techniques (Available for cross-technique analysis)")
        self.summary_label.setText(" · ".join(parts))


def _title(text: str) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet("font-weight: 600;")
    return label


def _restyle(widget: QWidget) -> None:
    """Re-evaluate a property-driven stylesheet rule after changing it."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)
