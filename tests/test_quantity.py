"""Values with uncertainty, including the real TOPAS notation."""

from __future__ import annotations

import pytest

from xbench_core.quantity import (
    Value,
    parse_bracket_value,
    parse_topas_value,
    parse_value,
)


class TestValue:
    def test_esd_must_be_non_negative(self):
        with pytest.raises(ValueError):
            Value(1.0, -0.1)

    def test_has_esd_distinguishes_none_from_zero(self):
        assert not Value(1.0, None).has_esd
        assert not Value(1.0, 0.0).has_esd
        assert Value(1.0, 0.001).has_esd

    def test_relative_esd(self):
        assert Value(4.0, 0.02).relative_esd == pytest.approx(0.005)
        assert Value(0.0, 0.02).relative_esd is None
        assert Value(4.0).relative_esd is None

    @pytest.mark.parametrize(
        ("value", "esd", "expected"),
        [
            (4.941081, 0.000544, "4.94108(54)"),
            (8.546756, 0.000951, "8.54676(95)"),
            (109.18559, 0.00938, "109.1856(94)"),
            (2.852788, 0.000178, "2.85279(18)"),
            (330.706, 1.944, "330.7(19)"),
        ],
    )
    def test_crystallographic_format(self, value, esd, expected):
        assert Value(value, esd).format() == expected

    def test_format_without_esd(self):
        assert Value(90.0).format() == "90"

    def test_format_with_unit(self):
        assert Value(4.941081, 0.000544, "Å").format(with_unit=True) == "4.94108(54) Å"


class TestTopasNotation:
    def test_parses_backtick_underscore(self):
        value = parse_topas_value("4.941081`_0.000544")
        assert value.value == pytest.approx(4.941081)
        assert value.esd == pytest.approx(0.000544)
        assert not value.fixed

    def test_parses_scientific_esd(self):
        value = parse_topas_value("6.80429667e-05`_7.277e-06")
        assert value.value == pytest.approx(6.80429667e-05)
        assert value.esd == pytest.approx(7.277e-06)

    def test_plain_number_is_a_fixed_parameter(self):
        value = parse_topas_value("90")
        assert value.value == 90.0
        assert value.esd is None
        assert value.fixed

    def test_rejects_garbage(self):
        with pytest.raises(ValueError):
            parse_topas_value("a @ refine")


class TestBracketNotation:
    def test_decimal_places_scale_the_esd(self):
        value = parse_bracket_value("4.94108(54)")
        assert value.value == pytest.approx(4.94108)
        assert value.esd == pytest.approx(0.00054)

    def test_integer_value(self):
        value = parse_bracket_value("330(19)")
        assert value.value == 330.0
        assert value.esd == pytest.approx(19.0)

    def test_round_trips_with_format(self):
        original = Value(4.941081, 0.000544)
        reparsed = parse_bracket_value(original.format())
        assert reparsed.value == pytest.approx(4.94108)
        assert reparsed.esd == pytest.approx(0.00054)


class TestParseValue:
    @pytest.mark.parametrize("text", ["4.94108(54)", "4.941081`_0.000544", "90"])
    def test_accepts_every_supported_notation(self, text):
        assert isinstance(parse_value(text), Value)

    def test_rejects_unknown_notation(self):
        with pytest.raises(ValueError):
            parse_value("4.94 +/- 0.01")
