"""The merged design system, as tokens and one stylesheet.

Baseline is the TOPAS **Lab Console** system: cool neutral surfaces, one cobalt
action colour, explicit semantic states, no decorative cards or gradients.  It
was designed for a dense scientific workbench, which is what this is.

From Origin-draw we keep the 4 px spacing scale and the path-field pattern
(label · expanding input · text button).  The CustomTkinter look is dropped —
it had no design document and would not survive being placed next to either.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["Tokens", "LIGHT", "SPACING", "stylesheet"]


@dataclass(frozen=True, slots=True)
class Tokens:
    """Colour roles.  Names match TOPAS ``DESIGN.md`` so the two stay comparable."""

    surface_window: str
    surface_panel: str
    surface_sunken: str
    surface_selection: str
    text_primary: str
    text_secondary: str
    text_inverse: str
    border_subtle: str
    border_strong: str
    action_primary: str
    action_hover: str
    action_pressed: str
    state_focus: str
    state_success: str
    state_warning: str
    state_error: str
    state_neutral: str


LIGHT = Tokens(
    surface_window="#F4F6F8",
    surface_panel="#FFFFFF",
    surface_sunken="#EEF2F6",
    surface_selection="#E4ECFF",
    text_primary="#172033",
    text_secondary="#536174",
    text_inverse="#FFFFFF",
    border_subtle="#D6DDE7",
    border_strong="#9AA8BA",
    action_primary="#2457C5",
    action_hover="#1C46A0",
    action_pressed="#173A86",
    state_focus="#2F6FED",
    state_success="#237A3B",
    state_warning="#A85D00",
    state_error="#B42318",
    state_neutral="#667085",
)

#: 4 px scale, carried over from Origin-draw's spacing tokens.
SPACING = {1: 4, 2: 8, 3: 12, 4: 16, 6: 24, 8: 32}


def stylesheet(tokens: Tokens = LIGHT) -> str:
    """The application stylesheet.

    Deliberately restrained: borders and tonal shifts only, no shadows,
    gradients or pill shapes.  Colour never carries state on its own — every
    status is paired with text.
    """
    t = tokens
    return f"""
    QWidget {{
        background: {t.surface_window};
        color: {t.text_primary};
        font-size: 10pt;
    }}
    QFrame#Panel, QGroupBox {{
        background: {t.surface_panel};
        border: 1px solid {t.border_subtle};
        border-radius: 2px;
    }}
    QGroupBox {{
        margin-top: {SPACING[3]}px;
        padding: {SPACING[3]}px;
        font-weight: 600;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: {SPACING[3]}px;
        padding: 0 {SPACING[1]}px;
        color: {t.text_secondary};
    }}

    /* ---- workflow rail ---- */
    QListWidget#WorkflowRail {{
        background: {t.surface_window};
        border: none;
        border-right: 1px solid {t.border_subtle};
        outline: none;
        padding: {SPACING[2]}px {SPACING[1]}px;
    }}
    QListWidget#WorkflowRail::item {{
        padding: {SPACING[3]}px {SPACING[3]}px;
        margin: 2px {SPACING[1]}px;
        border-radius: 2px;
        color: {t.text_secondary};
    }}
    QListWidget#WorkflowRail::item:selected {{
        background: {t.surface_selection};
        color: {t.text_primary};
        font-weight: 600;
    }}
    QListWidget#WorkflowRail::item:hover {{
        background: {t.surface_sunken};
    }}

    /* ---- actions ---- */
    QPushButton {{
        background: {t.surface_panel};
        border: 1px solid {t.border_strong};
        border-radius: 2px;
        padding: {SPACING[2]}px {SPACING[3]}px;
        min-height: 18px;
    }}
    QPushButton:focus {{
        border: 2px solid {t.state_focus};
    }}
    QPushButton:hover {{ background: {t.surface_sunken}; }}
    QPushButton:pressed {{ background: {t.surface_selection}; }}
    QPushButton:disabled {{
        color: {t.state_neutral};
        border-color: {t.border_subtle};
        background: {t.surface_sunken};
    }}
    QPushButton[primary="true"] {{
        background: {t.action_primary};
        color: {t.text_inverse};
        border-color: {t.action_primary};
        font-weight: 600;
    }}
    QPushButton[primary="true"]:hover {{ background: {t.action_hover}; }}
    QPushButton[primary="true"]:pressed {{ background: {t.action_pressed}; }}
    QPushButton[primary="true"]:disabled {{
        background: {t.surface_sunken};
        color: {t.state_neutral};
        border-color: {t.border_subtle};
    }}

    /* ---- inputs ---- */
    QLineEdit, QPlainTextEdit, QComboBox, QDoubleSpinBox {{
        background: {t.surface_panel};
        border: 1px solid {t.border_subtle};
        border-radius: 2px;
        padding: {SPACING[1]}px {SPACING[2]}px;
        selection-background-color: {t.surface_selection};
        selection-color: {t.text_primary};
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QDoubleSpinBox:focus {{
        border: 2px solid {t.state_focus};
    }}
    QLineEdit:read-only {{ background: {t.surface_sunken}; }}

    /* ---- suffix plot pages ---- */
    QTabWidget::pane {{
        background: {t.surface_panel};
        border: 1px solid {t.border_subtle};
        border-radius: 2px;
    }}
    QTabBar::tab {{
        background: {t.surface_sunken};
        color: {t.text_secondary};
        border: 1px solid {t.border_subtle};
        border-bottom: none;
        padding: {SPACING[2]}px {SPACING[3]}px;
        min-height: 18px;
    }}
    QTabBar::tab:hover {{
        background: {t.surface_selection};
        color: {t.text_primary};
    }}
    QTabBar::tab:selected {{
        background: {t.surface_panel};
        color: {t.text_primary};
        border-bottom: 2px solid {t.state_focus};
        font-weight: 600;
    }}

    /* ---- data surfaces ---- */
    QTreeWidget, QTableWidget, QTableView {{
        background: {t.surface_panel};
        alternate-background-color: {t.surface_sunken};
        border: 1px solid {t.border_subtle};
        gridline-color: {t.border_subtle};
        selection-background-color: {t.surface_selection};
        selection-color: {t.text_primary};
    }}
    QTableView {{
        outline: none;
        show-decoration-selected: 1;
    }}
    QTableView:focus {{
        border: 2px solid {t.state_focus};
    }}
    QTableView::item {{
        padding: {SPACING[1]}px {SPACING[2]}px;
        min-height: 22px;
    }}
    QTableView::item:selected {{
        background: {t.surface_selection};
        color: {t.text_primary};
    }}
    QTableView::indicator {{
        width: {SPACING[4]}px;
        height: {SPACING[4]}px;
    }}
    QHeaderView::section {{
        background: {t.surface_sunken};
        color: {t.text_secondary};
        border: none;
        border-bottom: 1px solid {t.border_subtle};
        border-right: 1px solid {t.border_subtle};
        padding: {SPACING[1]}px {SPACING[2]}px;
        font-weight: 600;
    }}

    /* ---- activity log ---- */
    QPlainTextEdit#ActivityLog {{
        background: {t.surface_sunken};
        border: 1px solid {t.border_subtle};
        font-family: "Cascadia Mono", "Consolas", monospace;
        font-size: 9pt;
    }}

    QLabel#Hint {{ color: {t.text_secondary}; }}

    /* A failure the user has to be able to read and copy — not a tooltip. */
    QLabel#Detail {{
        background: {t.surface_sunken};
        border: 1px solid {t.state_error};
        border-left: 3px solid {t.state_error};
        border-radius: 2px;
        padding: {SPACING[2]}px {SPACING[3]}px;
        color: {t.text_primary};
        font-family: "Cascadia Mono", "Consolas", monospace;
        font-size: 9pt;
    }}
    QLabel[state="success"] {{ color: {t.state_success}; }}
    QLabel[state="warning"] {{ color: {t.state_warning}; }}
    QLabel[state="error"] {{ color: {t.state_error}; }}
    QLabel[state="neutral"] {{ color: {t.state_neutral}; }}

    QStatusBar {{
        background: {t.surface_sunken};
        border-top: 1px solid {t.border_subtle};
        color: {t.text_secondary};
    }}
    QSplitter::handle {{ background: {t.border_subtle}; }}
    """

