from __future__ import annotations

# Deprecated: this module is superseded by xbench_app.theme.stylesheet.
# Kept for reference only; the GUI now loads the unified xbench theme.

from typing import Final


LAB_CONSOLE_QSS: Final = """
QMainWindow, QWidget {
    background: #F4F6F8;
    color: #172033;
    font-family: "Segoe UI Variable", "Segoe UI";
    font-size: 10pt;
}
QFrame#commandBar {
    background: #FFFFFF;
    border-bottom: 1px solid #D6DDE7;
}
QFrame#workflowRail {
    background: #EEF2F6;
    border-right: 1px solid #D6DDE7;
}
QFrame#workspaceHeader, QFrame#activityHeader {
    background: #FFFFFF;
    border-bottom: 1px solid #D6DDE7;
}
QFrame#activityPanel {
    background: #FFFFFF;
    border-top: 1px solid #D6DDE7;
}
QLabel#appTitle {
    font-size: 12pt;
    font-weight: 600;
}
QLabel#workspaceTitle {
    font-size: 15pt;
    font-weight: 600;
}
QLabel#workspaceSubtitle, QLabel#contextPath, QLabel#helperText {
    color: #536174;
}
QLabel#railLabel {
    color: #536174;
    font-size: 9pt;
    font-weight: 600;
}
QPushButton, QToolButton {
    min-height: 30px;
    padding: 0 12px;
    background: #FFFFFF;
    border: 1px solid #9AA8BA;
    border-radius: 4px;
}
QPushButton:hover, QToolButton:hover {
    border-color: #2457C5;
    background: #F7F9FD;
}
QPushButton:pressed, QToolButton:pressed {
    background: #E4ECFF;
}
QPushButton:focus, QToolButton:focus, QLineEdit:focus,
QTextEdit:focus, QTableWidget:focus, QDoubleSpinBox:focus {
    border: 2px solid #2F6FED;
}
QPushButton:disabled, QToolButton:disabled {
    color: #8C97A8;
    background: #EEF2F6;
    border-color: #D6DDE7;
}
QPushButton[role="primary"] {
    color: #FFFFFF;
    background: #2457C5;
    border-color: #2457C5;
    font-weight: 600;
}
QPushButton[role="primary"]:hover {
    background: #1C46A0;
    border-color: #1C46A0;
}
QPushButton[role="primary"]:pressed {
    background: #173A86;
    border-color: #173A86;
}
QPushButton[role="primary"]:disabled {
    color: #FFFFFF;
    background: #9AA8BA;
    border-color: #9AA8BA;
}
QPushButton[role="nav"] {
    min-height: 42px;
    padding: 0 12px;
    text-align: left;
    color: #536174;
    background: transparent;
    border: 0;
    border-left: 3px solid transparent;
    border-radius: 0;
}
QPushButton[role="nav"]:hover {
    color: #172033;
    background: #FFFFFF;
}
QPushButton[role="nav"]:checked {
    color: #172033;
    background: #E4ECFF;
    border-left-color: #2457C5;
    font-weight: 600;
}
QLineEdit, QTextEdit, QDoubleSpinBox {
    min-height: 30px;
    background: #FFFFFF;
    border: 1px solid #D6DDE7;
    border-radius: 3px;
    selection-background-color: #E4ECFF;
    selection-color: #172033;
}
QLineEdit, QDoubleSpinBox {
    padding: 0 8px;
}
QTextEdit {
    padding: 6px;
}
QGroupBox {
    margin-top: 12px;
    padding: 14px 12px 12px 12px;
    background: #FFFFFF;
    border: 1px solid #D6DDE7;
    border-radius: 4px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    background: #FFFFFF;
}
QTableWidget {
    background: #FFFFFF;
    alternate-background-color: #F7F9FC;
    border: 1px solid #D6DDE7;
    gridline-color: #E7EBF1;
    selection-background-color: #E4ECFF;
    selection-color: #172033;
}
QTableWidget::item {
    min-height: 30px;
    padding: 4px 7px;
}
QHeaderView::section {
    min-height: 30px;
    padding: 4px 7px;
    color: #172033;
    background: #EEF2F6;
    border: 0;
    border-right: 1px solid #D6DDE7;
    border-bottom: 1px solid #D6DDE7;
    font-size: 9pt;
    font-weight: 600;
}
QSplitter::handle {
    background: #D6DDE7;
}
QSplitter::handle:horizontal {
    width: 1px;
}
QSplitter::handle:vertical {
    height: 1px;
}
QScrollBar:vertical, QScrollBar:horizontal {
    background: #EEF2F6;
    border: 0;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #9AA8BA;
    border-radius: 4px;
    min-height: 24px;
    min-width: 24px;
}
QStatusBar {
    background: #FFFFFF;
    border-top: 1px solid #D6DDE7;
    color: #536174;
}
"""
