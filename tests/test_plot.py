"""Preview construction, the fit-figure convention, and CJK font selection."""

from __future__ import annotations

import os

import numpy as np
import pytest

os.environ.setdefault("MPLBACKEND", "Agg")

from xbench_core.discovery import scan  # noqa: E402
from xbench_core.kinds import DataKind  # noqa: E402
from xbench_origin.style import PUBLICATION, Role  # noqa: E402
from xbench_plot import (  # noqa: E402
    Curve,
    available_cjk_font,
    build_figure,
    configure_cjk_fonts,
    curves_for_kind,
    plottable_kinds,
    preview_for_kind,
    save_png,
)
from xbench_plot.figures import MAX_MARKERS, auto_x_limits  # noqa: E402
from xbench_plot.labels import to_mathtext  # noqa: E402


def make_tree(root):
    processed = root / "S1"
    processed.mkdir(parents=True)
    # A decaying oscillation: real signal below r≈4, noise floor after.
    r = np.arange(0, 40, 0.01)
    g = np.sin(r * 6) * np.exp(-r / 1.2)
    body = "\n".join(f"{a:.4f} {b:.6f}" for a, b in zip(r, g, strict=True))
    (processed / "S1-qmax20.gr").write_text(body + "\n", encoding="utf-8")
    (processed / "S1-qmax20.sq").write_text(body + "\n", encoding="utf-8")
    (processed / "S1.xye").write_text(
        "\n".join(f"{1 + i * 0.02:.4f} {100 + i} {i * 0.1:.2f}" for i in range(200)) + "\n",
        encoding="utf-8",
    )
    fit = root / "fit"
    fit.mkdir()
    r2 = np.arange(1, 20, 0.01)
    obs = np.sin(r2 * 5)
    calc = np.sin(r2 * 5) * 0.95
    diff = calc - obs - 8.0          # the group's real sign convention
    (fit / "S1-qmax20_x-ray_pdf_fit.fgr").write_text(
        "r Gcalc Gobs Gdiff\n"
        + "\n".join(
            f"{a:.4f} {c:.6f} {o:.6f} {d:.6f}"
            for a, c, o, d in zip(r2, calc, obs, diff, strict=True)
        )
        + "\n",
        encoding="utf-8",
    )
    return root


@pytest.fixture
def group(tmp_path):
    return scan(make_tree(tmp_path / "data")).groups["S1"]


class TestCurves:
    def test_overlay_series_get_distinct_palette_slots(self, tmp_path):
        root = make_tree(tmp_path / "d")
        extra = root / "S1" / "S1-qmax30.gr"
        extra.write_text((root / "S1" / "S1-qmax20.gr").read_text(), encoding="utf-8")
        group = scan(root).groups["S1"]
        curves, _, _ = curves_for_kind(group, DataKind.GR)
        assert len(curves) == 2
        assert curves[0].index != curves[1].index

    def test_highest_qmax_is_drawn_first(self, tmp_path):
        root = make_tree(tmp_path / "d")
        (root / "S1" / "S1-qmax30.gr").write_text(
            (root / "S1" / "S1-qmax20.gr").read_text(), encoding="utf-8"
        )
        curves, _, _ = curves_for_kind(scan(root).groups["S1"], DataKind.GR)
        assert "qmax30" in curves[0].label

    def test_qmax_reaches_the_legend_label(self, group):
        curves, _, _ = curves_for_kind(group, DataKind.GR)
        assert "20" in curves[0].label

    def test_a_fit_becomes_three_roles(self, group):
        curves, notes, _ = curves_for_kind(group, DataKind.FGR)
        assert [c.role for c in curves] == [Role.OBSERVED, Role.CALCULATED, Role.DIFFERENCE]
        assert any("calc_minus_obs" in note for note in notes)

    def test_the_difference_is_recomputed_not_copied(self, group):
        """The file stores Gcalc − Gobs; the preview must show Gobs − Gcalc."""
        curves, _, _ = curves_for_kind(group, DataKind.FGR)
        difference = next(c for c in curves if c.role is Role.DIFFERENCE)
        observed = next(c for c in curves if c.role is Role.OBSERVED)
        calculated = next(c for c in curves if c.role is Role.CALCULATED)
        residual = observed.y - calculated.y
        offset = np.mean(difference.y - residual)
        assert np.allclose(difference.y, residual + offset, atol=1e-9)
        assert offset < np.min(observed.y), "Show residuals below the data"

    def test_an_unreadable_file_becomes_a_warning_not_a_crash(self, tmp_path):
        root = make_tree(tmp_path / "d")
        (root / "S1" / "S1-qmax25.gr").write_text("not numeric\n", encoding="utf-8")
        curves, _, warnings = curves_for_kind(scan(root).groups["S1"], DataKind.GR)
        assert warnings and "S1-qmax25.gr" in warnings[0]
        assert curves, "One bad file must not clear the plot"

    def test_lorch_is_called_out(self, tmp_path):
        root = make_tree(tmp_path / "d")
        (root / "S1" / "S1-qmax20.lorch.gr").write_text(
            (root / "S1" / "S1-qmax20.gr").read_text(), encoding="utf-8"
        )
        _, notes, _ = curves_for_kind(scan(root).groups["S1"], DataKind.GR_LORCH)
        assert any("Lorch" in note for note in notes)


class TestAutoRange:
    def test_an_r_axis_is_trimmed_to_the_signal(self, group):
        curves, _, _ = curves_for_kind(group, DataKind.GR)
        limits = auto_x_limits(DataKind.GR, curves)
        assert limits is not None
        assert limits[1] < 20, "Crop after the signal decays"

    def test_a_q_axis_is_left_alone(self, group):
        curves, _, _ = curves_for_kind(group, DataKind.SQ)
        assert auto_x_limits(DataKind.SQ, curves) is None

    def test_the_offset_difference_curve_does_not_extend_the_range(self, group):
        curves, _, _ = curves_for_kind(group, DataKind.FGR)
        limits = auto_x_limits(DataKind.FGR, curves)
        assert limits is not None and limits[0] >= 1.0

    def test_no_curves_means_no_limits(self):
        assert auto_x_limits(DataKind.GR, []) is None


class TestFigure:
    def test_reference_line_is_drawn_for_sq(self, group):
        curves, _, _ = curves_for_kind(group, DataKind.SQ)
        figure = build_figure(DataKind.SQ, curves)
        axes = figure.axes[0]
        assert any(
            np.allclose(line.get_ydata(), 1.0) for line in axes.lines
        ), "S(Q) Expected y=1 Reference line"

    def test_axis_labels_come_from_the_profile(self, group):
        curves, _, _ = curves_for_kind(group, DataKind.GR)
        axes = build_figure(DataKind.GR, curves).axes[0]
        assert axes.get_xlabel() == "r (Å)"
        # mathtext, not the Unicode superscript: Microsoft YaHei has no U+207B.
        assert axes.get_ylabel() == "G(r) (Å$^{-2}$)"

    def test_no_unicode_superscript_survives_into_a_rendered_label(self, group):
        """A superscript the CJK font cannot draw becomes a box on Windows."""
        for kind in (DataKind.GR, DataKind.SQ, DataKind.FQ, DataKind.XYE):
            curves, _, _ = curves_for_kind(group, kind)
            axes = build_figure(kind, curves).axes[0]
            for text in (axes.get_xlabel(), axes.get_ylabel()):
                assert not any(ch in text for ch in "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻"), text

    def test_the_qmax_legend_entry_is_also_mathtext(self, group):
        curves, _, _ = curves_for_kind(group, DataKind.GR)
        assert not any(ch in curves[0].label for ch in "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")
        assert "$^{-1}$" in curves[0].label

    def test_dense_markers_are_thinned(self, group):
        curves, _, _ = curves_for_kind(group, DataKind.FGR)
        figure = build_figure(DataKind.FGR, curves)
        observed = figure.axes[0].lines[1]      # after the reference line
        every = observed.get_markevery()
        assert every is not None
        assert len(curves[0].x) // every <= MAX_MARKERS * 1.2

    def test_sparse_markers_are_left_alone(self):
        x = np.linspace(0, 1, 20)
        curves = [Curve("obs", x, x, Role.OBSERVED)]
        figure = build_figure(DataKind.FGR, curves)
        assert figure.axes[0].lines[-1].get_markevery() is None

    def test_explicit_limits_beat_auto_trim(self, group):
        curves, _, _ = curves_for_kind(group, DataKind.GR)
        axes = build_figure(DataKind.GR, curves, x_limits=(0.0, 5.0)).axes[0]
        assert axes.get_xlim() == pytest.approx((0.0, 5.0))

    def test_resolution_limit_is_not_annotated_when_off_plot(self, group):
        """2π/20 ≈ 0.31 Å sits left of a 1–20 Å fit window; don't draw it there."""
        curves, _, _ = curves_for_kind(group, DataKind.FGR)
        figure = build_figure(DataKind.FGR, curves, qmax=20.0, x_limits=(1.0, 20.0))
        assert not figure.axes[0].texts


class TestPreviewAndSave:
    def test_preview_reports_curve_count_and_notes(self, group):
        result = preview_for_kind(group, DataKind.FGR)
        assert result.curve_count == 3
        assert result.notes

    def test_an_empty_kind_warns_instead_of_returning_a_blank_figure(self, tmp_path):
        root = tmp_path / "empty"
        (root / "S9").mkdir(parents=True)
        (root / "S9" / "S9-qmax20.gr").write_text("1 2\n", encoding="utf-8")
        group = scan(root).groups["S9"]
        group.files.clear()
        result = preview_for_kind(group, DataKind.GR)
        assert result.curve_count == 0
        assert result.warnings

    def test_plottable_kinds_skips_what_cannot_be_drawn(self, group):
        assert DataKind.HKL_TICKS not in plottable_kinds(group)

    def test_save_png_writes_a_real_file(self, group, tmp_path):
        result = preview_for_kind(group, DataKind.GR)
        path = save_png(result.figure, tmp_path / "out" / "a.png", profile=PUBLICATION)
        assert path.exists() and path.stat().st_size > 10_000


class TestLabels:
    @pytest.mark.parametrize(
        ("plain", "expected"),
        [
            ("Å⁻¹", "Å$^{-1}$"),
            ("G(r) (Å⁻²)", "G(r) (Å$^{-2}$)"),
            ("k³·χ(k) (Å⁻³)", "k$^{3}$·χ(k) (Å$^{-3}$)"),
            ("S(Q)", "S(Q)"),
            ("2θ (°)", "2θ (°)"),
        ],
    )
    def test_conversion(self, plain, expected):
        assert to_mathtext(plain) == expected

    def test_a_run_of_superscripts_becomes_one_group(self):
        assert to_mathtext("x⁻¹²") == "x$^{-12}$"

    def test_text_without_superscripts_is_untouched(self):
        assert to_mathtext("Normalised μ(E)") == "Normalised μ(E)"


class TestFonts:
    def test_configure_is_idempotent(self):
        first = configure_cjk_fonts()
        assert configure_cjk_fonts() == first

    def test_it_reports_honestly_when_no_cjk_font_exists(self):
        assert available_cjk_font(("Unavailable font Ω",)) is None

    def test_the_cjk_font_goes_last_not_first(self):
        """First would shadow the Latin face, losing U+207B on Windows."""
        import matplotlib

        chosen = configure_cjk_fonts(force=True)
        if chosen is None:
            pytest.skip("this machine has no CJK font")
        stack = matplotlib.rcParams["font.sans-serif"]
        assert stack[-1] == chosen
        assert len(stack) > 1, "CJK Fallback font required, Additional fonts required"

    def test_the_font_is_not_duplicated_on_repeat_calls(self):
        import matplotlib

        chosen = configure_cjk_fonts(force=True)
        if chosen is None:
            pytest.skip("this machine has no CJK font")
        configure_cjk_fonts(force=True)
        assert matplotlib.rcParams["font.sans-serif"].count(chosen) == 1
