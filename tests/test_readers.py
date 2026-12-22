"""The unified table reader, exercised on the exact layouts the group's files use."""

from __future__ import annotations

import pytest

from xbench_core.errors import DataFormatError
from xbench_core.kinds import DataKind
from xbench_core.readers import (
    DifferenceConvention,
    fgr_difference_convention,
    read_table,
    read_typed,
)

# Layouts copied from real files in ExampleBatch and Example.
GR_TEXT = "0 0\n0.01 0.0637145\n0.02 0.125946\n0.03 0.185348\n"
XYE_TEXT = (
    "5.291746352463044811e-01\t3.262776427261445497e+04\t2.469462253342991858e+02\n"
    "5.454775077407915118e-01\t2.928140014623929892e+04\t1.712290145587411985e+02\n"
)
FGR_TEXT = (
    "r   Gcalc   Gobs   Gdiff\n"
    "1.000000 -0.660722 0.356335 -8.981581\n"
    "1.010000 -0.647838 0.365142 -8.977504\n"
)
XY_TEXT = "    1.500550    590.190460\n    1.501890    602.352380\n"
ATHENA_NOR = (
    "# XDI/1.0 Athena/0.9.26\n"
    "# Element.symbol: Cu\n"
    "# energy norm nbkg der\n"
    "8900.0  0.0021  0.0  0.0003\n"
    "8905.0  0.0044  0.0  0.0005\n"
)


def write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


class TestDelimiters:
    def test_whitespace(self, tmp_path):
        table = read_table(write(tmp_path, "a.gr", GR_TEXT))
        assert table.n_rows == 4
        assert table.n_columns == 2
        assert table.data[1, 1] == pytest.approx(0.0637145)

    def test_tab_with_scientific_notation(self, tmp_path):
        table = read_table(write(tmp_path, "a.xye", XYE_TEXT), min_columns=3)
        assert table.n_columns == 3
        assert table.data[0, 1] == pytest.approx(32627.76427261445)

    def test_comma(self, tmp_path):
        table = read_table(write(tmp_path, "a.csv", "1,2\n3,4\n"))
        assert table.data.tolist() == [[1.0, 2.0], [3.0, 4.0]]

    def test_leading_whitespace_is_fine(self, tmp_path):
        table = read_table(write(tmp_path, "a.xy", XY_TEXT))
        assert table.data[0, 0] == pytest.approx(1.500550)


class TestHeaders:
    def test_bare_header_row_names_the_columns(self, tmp_path):
        table = read_table(write(tmp_path, "a.fgr", FGR_TEXT), exact_columns=4)
        assert table.named_columns
        assert table.columns == ("r", "Gcalc", "Gobs", "Gdiff")
        assert table.column("Gobs")[0] == pytest.approx(0.356335)

    def test_comment_header_names_the_columns(self, tmp_path):
        table = read_table(write(tmp_path, "a.nor", ATHENA_NOR))
        assert table.columns == ("energy", "norm", "nbkg", "der")
        assert table.column("norm")[1] == pytest.approx(0.0044)

    def test_comment_lines_are_kept_for_provenance(self, tmp_path):
        table = read_table(write(tmp_path, "a.nor", ATHENA_NOR))
        assert any("Athena" in line for line in table.header_lines)
        assert any("Element.symbol: Cu" in line for line in table.header_lines)

    def test_generated_names_when_the_file_states_none(self, tmp_path):
        table = read_table(write(tmp_path, "a.gr", GR_TEXT))
        assert not table.named_columns
        assert table.columns == ("col0", "col1")


class TestFailures:
    def test_ragged_row_names_the_line(self, tmp_path):
        path = write(tmp_path, "a.gr", "1 2\n3 4\n5 6 7\n")
        with pytest.raises(DataFormatError) as excinfo:
            read_table(path)
        message = str(excinfo.value)
        assert "Step 3 row" in message
        assert "a.gr" in message

    def test_ragged_rows_are_never_silently_dropped(self, tmp_path):
        """A skipped row is a silently wrong figure — this must raise."""
        path = write(tmp_path, "a.gr", "1 2\n3\n5 6\n")
        with pytest.raises(DataFormatError):
            read_table(path)

    def test_empty_file(self, tmp_path):
        with pytest.raises(DataFormatError, match="No numeric rows found"):
            read_table(write(tmp_path, "a.gr", "\n\n# only comments\n"))

    def test_too_few_columns(self, tmp_path):
        with pytest.raises(DataFormatError, match="fewer than required"):
            read_table(write(tmp_path, "a.gr", GR_TEXT), min_columns=3)

    def test_exact_column_contract(self, tmp_path):
        with pytest.raises(DataFormatError, match="exactly 4 Column"):
            read_table(write(tmp_path, "a.fgr", GR_TEXT), exact_columns=4)

    def test_missing_file(self, tmp_path):
        with pytest.raises(DataFormatError, match="Cannot read"):
            read_table(tmp_path / "nope.gr")

    def test_unknown_column_name(self, tmp_path):
        table = read_table(write(tmp_path, "a.fgr", FGR_TEXT), exact_columns=4)
        with pytest.raises(KeyError, match="Gcalc"):
            table.column("Ycalc")


class TestReadTyped:
    def test_applies_the_kinds_contract(self, tmp_path):
        kind, table = read_typed(write(tmp_path, "s-qmax20_x-ray_pdf_fit.fgr", FGR_TEXT))
        assert kind is DataKind.FGR
        assert table.n_columns == 4

    def test_fills_in_contract_names_when_file_has_none(self, tmp_path):
        kind, table = read_typed(write(tmp_path, "s-qmax20.gr", GR_TEXT))
        assert kind is DataKind.GR
        assert table.columns == ("r", "gr")

    def test_lorch_gr_is_read_as_its_own_kind(self, tmp_path):
        kind, _ = read_typed(write(tmp_path, "s-qmax20.lorch.gr", GR_TEXT))
        assert kind is DataKind.GR_LORCH

    def test_xye_requires_three_columns(self, tmp_path):
        with pytest.raises(DataFormatError, match="fewer than required 3 Column"):
            read_typed(write(tmp_path, "s.xye", GR_TEXT))

    def test_fgr_with_two_columns_is_rejected(self, tmp_path):
        with pytest.raises(DataFormatError, match="exactly 4 Column"):
            read_typed(write(tmp_path, "s.fgr", GR_TEXT))

    def test_unrecognised_extension(self, tmp_path):
        with pytest.raises(DataFormatError, match="Unrecognized"):
            read_typed(write(tmp_path, "s.dat", GR_TEXT))


class TestFgrDifferenceConvention:
    """The sign of a fit residual is measured per file, never assumed."""

    def _table(self, tmp_path, convention: str, offset: float):
        r = [1.0, 1.1, 1.2, 1.3]
        gcalc = [-0.6, -0.5, -0.3, 0.1]
        gobs = [0.35, 0.30, 0.20, 0.05]
        if convention == "calc_minus_obs":
            gdiff = [c - o + offset for c, o in zip(gcalc, gobs, strict=True)]
        else:
            gdiff = [o - c + offset for c, o in zip(gcalc, gobs, strict=True)]
        lines = ["r Gcalc Gobs Gdiff"]
        lines += [f"{a} {b} {c} {d}" for a, b, c, d in zip(r, gcalc, gobs, gdiff, strict=True)]
        path = tmp_path / "s.fgr"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return read_typed(path)[1]

    def test_detects_calc_minus_obs(self, tmp_path):
        table = self._table(tmp_path, "calc_minus_obs", -8.0)
        convention, offset = fgr_difference_convention(table)
        assert convention is DifferenceConvention.CALC_MINUS_OBS
        assert offset == pytest.approx(-8.0)

    def test_detects_obs_minus_calc(self, tmp_path):
        table = self._table(tmp_path, "obs_minus_calc", -3.5)
        convention, offset = fgr_difference_convention(table)
        assert convention is DifferenceConvention.OBS_MINUS_CALC
        assert offset == pytest.approx(-3.5)

    def test_a_non_residual_difference_column_is_unknown_not_guessed(self, tmp_path):
        path = tmp_path / "s.fgr"
        path.write_text(
            "r Gcalc Gobs Gdiff\n1 1 2 99\n2 2 3 -4\n3 3 4 17\n", encoding="utf-8"
        )
        convention, offset = fgr_difference_convention(read_typed(path)[1])
        assert convention is DifferenceConvention.UNKNOWN
        assert offset != offset  # nan

    def test_rejects_a_table_that_is_not_fgr_shaped(self, tmp_path):
        table = read_table(write(tmp_path, "a.gr", GR_TEXT))
        with pytest.raises(DataFormatError, match="four columns"):
            fgr_difference_convention(table)
