"""Design-contract assertions for the PDF workbench rewrite."""

from __future__ import annotations

from pathlib import Path
from typing import Final

import pytest

PROJECT_ROOT: Final = Path(__file__).resolve().parents[1]
DESIGN_PATH: Final = PROJECT_ROOT / "DESIGN.md"
PDF_CONTRACT_SNIPPETS: Final[tuple[str, ...]] = (
    "PDF / G(r) Workbench Contract",
    "PDF command bar",
    "native OriginPro export actions",
    "Origin export targets auto-number rather than overwrite",
    "Plot warnings remain a single bounded summary line",
    "file picker, directory picker, and drag/drop",
    "Accepted suffixes are `.iq`, `.sq`, `.fq`, `.gr`, `.lorch.gr`, and `.fgr`",
    "central inventory remains `QAbstractTableModel` + `QTableView`",
    "six fixed native tabs in suffix order",
    "Each tab owns one Matplotlib canvas",
    "render only items of that exact `DataKind`",
    "right inspector",
    "bottom activity drawer",
    "status bar reports",
    "2 px `state.focus`",
    "minimum logical window size is 1180 x 760",
    "reference HTML is untrusted read-only product input",
    "must never execute reference HTML",
    "Do not use gradients, emoji, QWebEngine, CDN assets",
    "state vocabulary remains `empty`, `ready`, `busy`, `warning`, `error`, "
    "`complete`, `paused`, and `cancelled`",
    "Report export targets require explicit overwrite confirmation",
    "Current Todo 1 visual matrix is Chinese/light at 100, 125, 150, "
    "and 200 percent only",
    "English and dark mode screenshots remain future global-shell work",
)


def read_design_contract() -> str:
    return DESIGN_PATH.read_text(encoding="utf-8")


def collapse_whitespace(text: str) -> str:
    return " ".join(text.split())


def assert_contains_all(text: str, snippets: tuple[str, ...]) -> None:
    normalized_text = collapse_whitespace(text)
    missing = [
        snippet
        for snippet in snippets
        if collapse_whitespace(snippet) not in normalized_text
    ]
    assert not missing, "Missing design contract text: " + ", ".join(missing)


def assert_pdf_contract(text: str) -> None:
    assert_contains_all(text, PDF_CONTRACT_SNIPPETS)


def test_global_shell_contract_when_reading_design_doc() -> None:
    # Given: the current design contract is the source of truth for UI work.
    design = read_design_contract()

    # When/Then: global IA, tokens, model/view, accessibility, and DPI rules exist.
    assert_contains_all(
        design,
        (
            "left project/module rail",
            "central workspace",
            "right inspector",
            "bottom activity drawer",
            "command bar",
            "status bar",
            "surface.window",
            "state.focus",
            "QAbstractTableModel",
            "QTableView",
            "QTableWidget` is prohibited",
            "100, 125, 150, and 200 percent",
            "visible 2 px `state.focus` outline",
            "F6",
            "Chinese | Light | 100, 125, 150, 200",
            "English | Dark | 100, 125, 150, 200",
        ),
    )


def test_pdf_workbench_contract_when_reading_design_doc() -> None:
    # Given: Todo 1 requires the PDF/G(r) workbench contract to be explicit.
    design = read_design_contract()

    # When/Then: the contract names the native surfaces, states, trust boundary, and QA scope.
    assert_pdf_contract(design)


def test_pdf_contract_fixture_when_missing_plot_and_state_is_rejected() -> None:
    # Given: an intentionally incomplete fixture omits one required component and state.
    incomplete_parts = [
        snippet
        for snippet in PDF_CONTRACT_SNIPPETS
        if snippet != "six fixed native tabs in suffix order"
    ]
    incomplete_parts[incomplete_parts.index(
        "state vocabulary remains `empty`, `ready`, `busy`, `warning`, `error`, "
        "`complete`, `paused`, and `cancelled`"
    )] = (
        "state vocabulary remains `empty`, `ready`, `busy`, `warning`, `error`, "
        "`paused`, and `cancelled`"
    )
    incomplete_contract = "\n".join(incomplete_parts)

    # When/Then: the shared contract helper rejects the incomplete fixture.
    with pytest.raises(AssertionError, match="six fixed native tabs in suffix order"):
        assert_pdf_contract(incomplete_contract)

