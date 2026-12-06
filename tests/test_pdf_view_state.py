"""Immutable PDF display state and stack transforms."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from xbench_core.discovery import scan
from xbench_core.kinds import DataKind
from xbench_core.readers import fgr_difference_convention, read_typed
from xbench_origin.style import Role
from xbench_plot import curves_for_kind
from xbench_plot.figures import Curve
from xbench_plot.pdf_views import (
    PdfCurveIdentity,
    PdfRangeError,
    PdfViewMode,
    PdfViewState,
    apply_pdf_view,
    curve_identity,
    is_q_space_kind,
    is_real_space_kind,
    update_r_range,
)


@pytest.fixture
def fgr_view_fixture(
    tmp_path: Path,
) -> tuple[list[Curve], list[str], list[str], str, float]:
    processed = tmp_path / "fit"
    processed.mkdir()
    r = np.array([1.0, 2.0, 3.0])
    calc = np.array([1.0, 2.0, 3.0])
    obs = np.array([1.5, 1.0, 2.0])
    diff = calc - obs - 4.0
    path = processed / "S1-qmax20_x-ray_pdf_fit.fgr"
    path.write_text(
        "r Gcalc Gobs Gdiff\n"
        + "\n".join(
            f"{a} {c} {o} {d}"
            for a, c, o, d in zip(r, calc, obs, diff, strict=True)
        )
        + "\n",
        encoding="utf-8",
    )
    group = scan(tmp_path).groups["S1"]
    curves, notes, warnings = curves_for_kind(group, DataKind.FGR)
    _, table = read_typed(path)
    convention, offset = fgr_difference_convention(table)
    return curves, notes, warnings, str(convention), offset


def _curve(label: str, y: np.ndarray, *, index: int = 0) -> Curve:
    x = np.array([1.0, 2.0, 3.0])
    return Curve(label, x, y, Role.SERIES, index)


class TestBaselineCharacterization:
    def test_fgr_curves_keep_existing_roles_and_difference_convention(
        self,
        fgr_view_fixture: tuple[list[Curve], list[str], list[str], str, float],
    ):
        """Given existing FGR curves; When viewed; Then roles and values stay intact."""
        curves, notes, warnings, convention, offset = fgr_view_fixture

        assert warnings == []
        assert [curve.role for curve in curves] == [
            Role.OBSERVED,
            Role.CALCULATED,
            Role.DIFFERENCE,
        ]
        assert convention == "calc_minus_obs"
        assert offset == -4.0
        assert any("calc_minus_obs" in note for note in notes)


class TestPdfViewMembership:
    def test_total_scattering_q_and_r_kinds_are_named(self):
        """Given all DataKind values; When classified; Then only PDF Q/r kinds match."""
        assert [kind for kind in DataKind if is_q_space_kind(kind)] == [
            DataKind.IQ,
            DataKind.SQ,
            DataKind.FQ,
        ]
        assert [kind for kind in DataKind if is_real_space_kind(kind)] == [
            DataKind.GR,
            DataKind.GR_LORCH,
            DataKind.FGR,
        ]


class TestPdfViewTransform:
    def test_overlay_returns_copies_with_identical_values(self):
        """Given curves; When overlay is applied; Then values match and arrays are fresh."""
        source = [_curve("a", np.array([1.0, 2.0, 3.0]))]
        original_y = source[0].y.copy()

        result = apply_pdf_view(DataKind.GR, source, PdfViewState(mode=PdfViewMode.OVERLAY))

        assert result[0] is not source[0]
        assert result[0].x is not source[0].x
        assert result[0].y is not source[0].y
        assert np.array_equal(result[0].y, original_y)
        assert np.array_equal(source[0].y, original_y)

    def test_stack_offsets_are_deterministic_and_do_not_mutate_sources(self):
        """Given varied curves; When stacked twice; Then offsets stay stable."""
        source = [
            _curve("a", np.array([0.0, 2.0, 4.0]), index=0),
            _curve("b", np.array([10.0, 12.0, 14.0]), index=1),
        ]
        original = [curve.y.copy() for curve in source]

        state = PdfViewState(mode=PdfViewMode.STACK)
        first = apply_pdf_view(DataKind.GR, source, state)
        second = apply_pdf_view(DataKind.GR, source, state)

        assert np.array_equal(first[0].y, original[0])
        assert np.array_equal(first[1].y, original[1] + 4.8)
        assert np.array_equal(first[1].y, second[1].y)
        assert np.array_equal(source[1].y, original[1])

    def test_stack_separates_flat_curves_with_nonzero_fallback(self):
        """Given flat curves; When stacked; Then later traces are visibly separated."""
        source = [
            _curve("a", np.array([2.0, 2.0, 2.0]), index=0),
            _curve("b", np.array([2.0, 2.0, 2.0]), index=1),
        ]

        result = apply_pdf_view(DataKind.GR, source, PdfViewState(mode=PdfViewMode.STACK))

        assert np.array_equal(result[0].y, np.array([2.0, 2.0, 2.0]))
        assert np.array_equal(result[1].y, np.array([3.2, 3.2, 3.2]))

    def test_empty_stack_returns_empty_result(self):
        """Given no curves; When stacked; Then the transform stays empty."""
        result = apply_pdf_view(DataKind.GR, [], PdfViewState(mode=PdfViewMode.STACK))

        assert result == ()

    def test_selected_curve_identities_filter_without_reindexing(self):
        """Given a selected identity; When transformed; Then only that curve is displayed."""
        source = [
            _curve("a", np.array([1.0, 1.0, 1.0]), index=3),
            _curve("b", np.array([2.0, 2.0, 2.0]), index=4),
        ]
        selected = (PdfCurveIdentity(label="b", role=Role.SERIES, index=4),)

        result = apply_pdf_view(
            DataKind.GR,
            source,
            PdfViewState(mode=PdfViewMode.OVERLAY, selected=selected),
        )

        assert [curve_identity(curve) for curve in result] == list(selected)
        assert result[0].index == 4


class TestPdfRangeValidation:
    @pytest.mark.parametrize(
        ("start", "stop"),
        [(float("nan"), 4.0), (2.0, 2.0), (3.0, 2.0)],
    )
    def test_invalid_range_raises_typed_error_and_preserves_state(
        self,
        start: float,
        stop: float,
    ):
        """Given previous state; When range is invalid; Then caller keeps previous state."""
        previous = PdfViewState(mode=PdfViewMode.OVERLAY)

        with pytest.raises(PdfRangeError):
            update_r_range(previous, DataKind.GR, (start, stop))

        assert previous.r_range is None

    def test_r_range_only_applies_to_real_pdf_kinds(self):
        """Given a q-space kind; When range is set; Then typed rejection is raised."""
        previous = PdfViewState(mode=PdfViewMode.OVERLAY)

        with pytest.raises(PdfRangeError):
            update_r_range(previous, DataKind.SQ, (1.0, 5.0))

        assert update_r_range(previous, DataKind.FGR, (1.0, 5.0)).r_range == (1.0, 5.0)
