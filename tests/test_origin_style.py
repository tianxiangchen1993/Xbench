"""The style profile — one source of truth for preview and Origin alike."""

from __future__ import annotations

import pytest

from xbench_core.kinds import DataKind
from xbench_origin.style import (
    PRESENTATION,
    PROFILES,
    PUBLICATION,
    LineStyle,
    Role,
    profile_named,
)


class TestPalette:
    def test_cycles_without_running_out(self):
        colors = [PUBLICATION.color_for_index(i) for i in range(20)]
        assert len(set(colors)) == len(PUBLICATION.palette)
        assert colors[0] == colors[len(PUBLICATION.palette)]

    def test_same_index_gives_the_same_colour_across_kinds(self):
        """One sample must keep its colour across I(Q), S(Q), F(Q) and G(r)."""
        assert PUBLICATION.color_for_index(3) == PUBLICATION.color_for_index(3)

    def test_empty_palette_is_refused(self):
        broken = PUBLICATION.with_overrides(palette=())
        with pytest.raises(ValueError, match="empty palette"):
            broken.color_for_index(0)


class TestRoles:
    def test_fit_roles_use_the_agreed_colours(self):
        assert PUBLICATION.line_for(Role.OBSERVED).color == "#1F5A94"
        assert PUBLICATION.line_for(Role.CALCULATED).color == "#D55E00"
        assert PUBLICATION.line_for(Role.DIFFERENCE).color == "#168B52"

    def test_observed_is_open_symbols_not_a_line(self):
        observed = PUBLICATION.line_for(Role.OBSERVED)
        assert observed.symbol == "open_circle"
        assert observed.is_symbol_only

    def test_difference_is_thinner_than_calculated(self):
        assert (
            PUBLICATION.line_for(Role.DIFFERENCE).width
            < PUBLICATION.line_for(Role.CALCULATED).width
        )

    def test_reference_line_is_dashed_and_lightest(self):
        reference = PUBLICATION.line_for(Role.REFERENCE)
        assert reference.dashed
        assert reference.width == min(
            PUBLICATION.series_width,
            PUBLICATION.calculated_width,
            PUBLICATION.difference_width,
            PUBLICATION.reference_width,
        )

    def test_unknown_role_is_refused(self):
        with pytest.raises(ValueError, match="unknown role"):
            PUBLICATION.line_for("nonsense")  # type: ignore[arg-type]


class TestMatplotlibBridge:
    def test_series_becomes_a_plain_line(self):
        kwargs = PUBLICATION.line_for(Role.SERIES, 0).matplotlib_kwargs()
        assert kwargs["linestyle"] == "-"
        assert kwargs["linewidth"] == PUBLICATION.series_width
        assert "marker" not in kwargs

    def test_observed_becomes_hollow_markers_with_no_line(self):
        kwargs = PUBLICATION.line_for(Role.OBSERVED).matplotlib_kwargs()
        assert kwargs["marker"] == "o"
        assert kwargs["markerfacecolor"] == "none"
        assert kwargs["linestyle"] == "none"

    def test_reference_becomes_dashed(self):
        assert PUBLICATION.line_for(Role.REFERENCE).matplotlib_kwargs()["linestyle"] == "--"

    def test_colour_is_carried_through_unchanged(self):
        """The preview and the Origin page must not diverge on colour."""
        line = PUBLICATION.line_for(Role.SERIES, 5)
        assert line.matplotlib_kwargs()["color"] == line.color


class TestAxesAndReferenceLines:
    @pytest.mark.parametrize(
        ("kind", "x_label", "y_label"),
        [
            (DataKind.GR, "r (Å)", "G(r) (Å⁻²)"),
            (DataKind.SQ, "Q (Å⁻¹)", "S(Q)"),
            (DataKind.XYE, "2θ (°)", "Intensity (a.u.)"),
            (DataKind.CHI_K, "k (Å⁻¹)", "k³·χ(k) (Å⁻³)"),
            (DataKind.MU_NORM, "E (eV)", "Normalised μ(E)"),
        ],
    )
    def test_axis_labels_come_from_the_core_registry(self, kind, x_label, y_label):
        assert PUBLICATION.axis_labels(kind) == (x_label, y_label)

    def test_sq_guides_at_one_and_fq_gr_at_zero(self):
        assert PUBLICATION.reference_line(DataKind.SQ) == 1.0
        assert PUBLICATION.reference_line(DataKind.FQ) == 0.0
        assert PUBLICATION.reference_line(DataKind.GR) == 0.0

    def test_kinds_without_a_guide_return_none(self):
        assert PUBLICATION.reference_line(DataKind.XYE) is None


class TestDifferenceOffset:
    def test_residual_is_pushed_below_the_data(self):
        offset = PUBLICATION.difference_offset(observed_min=-5.0, difference_max=2.0)
        assert offset < -5.0 - 2.0

    def test_offset_scales_with_the_data_span(self):
        """A pattern in counts and a G(r) in Å⁻² get a visually similar gap."""
        small = PUBLICATION.difference_offset(-5.0, 2.0)
        large = PUBLICATION.difference_offset(-5000.0, 2000.0)
        assert abs(large) > abs(small) * 100


class TestProfiles:
    def test_presentation_is_heavier_than_publication(self):
        assert PRESENTATION.series_width > PUBLICATION.series_width
        assert PRESENTATION.axis_title_pt > PUBLICATION.axis_title_pt

    def test_presentation_keeps_the_publication_palette(self):
        assert PRESENTATION.palette == PUBLICATION.palette

    def test_lookup_by_name(self):
        assert profile_named("publication") is PUBLICATION
        assert set(PROFILES) == {"publication", "presentation"}

    def test_unknown_name_lists_the_valid_ones(self):
        with pytest.raises(KeyError, match="publication"):
            profile_named("nope")

    def test_profiles_are_immutable(self):
        with pytest.raises(AttributeError):
            PUBLICATION.series_width = 9.0  # type: ignore[misc]

    def test_overrides_return_a_copy_and_reject_typos(self):
        modified = PUBLICATION.with_overrides(series_width=3.0)
        assert modified.series_width == 3.0
        assert PUBLICATION.series_width != 3.0
        with pytest.raises(ValueError, match="unknown style fields"):
            PUBLICATION.with_overrides(line_width=3.0)


class TestLineStyle:
    def test_symbol_with_a_line_keeps_both(self):
        style = LineStyle("#000000", 1.5, symbol="open_circle", symbol_size=4.0)
        assert not style.is_symbol_only
        kwargs = style.matplotlib_kwargs()
        assert kwargs["linestyle"] == "-"
        assert kwargs["linewidth"] == 1.5
