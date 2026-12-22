"""① Data folder — standard §3.1.

Deliberately does not scan.  Scanning is Step 3's primary action because it can
be slow and the user may still want to change the output folder first.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from xbench_app.workflow.profile import WorkbenchProfile

__all__ = ["Step1Source"]


class Step1Source(QWidget):
    """Folder picker + recent-5 + inline validation (standard §3.1's Completion criteria)."""

    folder_changed = Signal(str)
    #: Fired on blur (or after Browse…/Recent folders), not per keystroke — the shell
    #: runs its suffix check here, not on every character typed.
    folder_committed = Signal(str)
    recent_picked = Signal(str)

    def __init__(self, profile: WorkbenchProfile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.profile = profile
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        layout.addWidget(_title("① Data folder"))
        hint = QLabel(f"Folder with processed data.supported extensions: {self._suffix_hint()}")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.folder_edit = QLineEdit()
        self.folder_edit.setPlaceholderText("Select or paste a data directory")
        self.folder_edit.textChanged.connect(self.folder_changed)
        self.folder_edit.editingFinished.connect(
            lambda: self.folder_committed.emit(self.folder_text())
        )
        row.addWidget(self.folder_edit, 1)
        self.browse_button = QPushButton("Choose folder…")
        self.browse_button.setProperty("primary", True)
        self.browse_button.clicked.connect(self._browse)
        row.addWidget(self.browse_button)
        layout.addLayout(row)

        self.validation_label = QLabel("")
        self.validation_label.setWordWrap(True)
        layout.addWidget(self.validation_label)

        layout.addWidget(_title("Recent folders"))
        self.recent_row = QHBoxLayout()
        self.recent_row.setSpacing(8)
        self._recent_empty = QLabel(" (None yet)")
        self._recent_empty.setObjectName("Hint")
        self.recent_row.addWidget(self._recent_empty)
        self.recent_row.addStretch(1)
        layout.addLayout(self.recent_row)
        layout.addStretch(1)

    def _suffix_hint(self) -> str:
        return "  ".join(f".{kind.value}" for kind in self.profile.kinds)

    def _browse(self) -> None:  # pragma: no cover - needs a real dialog
        chosen = QFileDialog.getExistingDirectory(self, "Choose data directory")
        if chosen:
            self.folder_edit.setText(chosen)
            self.folder_committed.emit(chosen)

    # ---- state ------------------------------------------------------------

    def folder_text(self) -> str:
        return self.folder_edit.text().strip()

    def set_folder(self, text: str) -> None:
        self.folder_edit.setText(text)

    def set_validation(self, state: str, message: str) -> None:
        """``state`` is ``"success" | "warning" | "error" | "neutral"``."""
        self.validation_label.setText(message)
        self.validation_label.setProperty("state", state)
        self.validation_label.style().unpolish(self.validation_label)
        self.validation_label.style().polish(self.validation_label)

    def set_recent(self, folders: list[str]) -> None:
        while self.recent_row.count():
            item = self.recent_row.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if not folders:
            empty = QLabel(" (None yet)")
            empty.setObjectName("Hint")
            self.recent_row.addWidget(empty)
        else:
            for folder in folders[:5]:
                button = QPushButton(Path(folder).name or folder)
                button.setToolTip(folder)
                button.clicked.connect(lambda _=False, f=folder: self.recent_picked.emit(f))
                self.recent_row.addWidget(button)
        self.recent_row.addStretch(1)

    def set_busy(self, busy: bool) -> None:
        self.folder_edit.setEnabled(not busy)


def _title(text: str) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet("font-weight: 600;")
    return label
