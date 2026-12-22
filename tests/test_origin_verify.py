"""No-tolerance image comparison — the check that makes "it looked fine" testable."""

from __future__ import annotations

import pytest

from xbench_origin.errors import VerificationError
from xbench_origin.verify import compare_png, verify_all

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402


def png(path, size=(40, 30), color=(255, 255, 255), pixels=None):
    image = Image.new("RGB", size, color)
    for xy, value in (pixels or {}).items():
        image.putpixel(xy, value)
    image.save(path)
    return path


class TestIdentical:
    def test_identical_images_match(self, tmp_path):
        a = png(tmp_path / "a.png")
        b = png(tmp_path / "b.png")
        result = compare_png(a, b)
        assert result.matches
        assert result.differing_pixels == 0

    def test_no_diff_image_is_written_on_success(self, tmp_path):
        diff = tmp_path / "diff" / "d.png"
        compare_png(
            png(tmp_path / "a.png"), png(tmp_path / "b.png"), diff_image=diff
        )
        assert not diff.exists(), "A successful run must not leave a difference image, Keep the folder unambiguous"

    def test_label_defaults_to_the_expected_stem(self, tmp_path):
        result = compare_png(png(tmp_path / "gr.png"), png(tmp_path / "b.png"))
        assert result.label == "gr"
        assert "Pixel match" in result.describe()


class TestDifferences:
    def test_a_single_changed_pixel_is_caught(self, tmp_path):
        """No tolerance: one pixel is a failure, because it means real drift."""
        a = png(tmp_path / "a.png")
        b = png(tmp_path / "b.png", pixels={(5, 5): (254, 255, 255)})
        result = compare_png(a, b)
        assert not result.matches
        assert result.differing_pixels == 1
        assert result.max_channel_difference == 1

    def test_counts_and_max_channel_difference(self, tmp_path):
        a = png(tmp_path / "a.png")
        b = png(
            tmp_path / "b.png",
            pixels={(1, 1): (0, 0, 0), (2, 2): (200, 255, 255)},
        )
        result = compare_png(a, b)
        assert result.differing_pixels == 2
        assert result.max_channel_difference == 255

    def test_differing_fraction(self, tmp_path):
        a = png(tmp_path / "a.png", size=(10, 10))
        b = png(tmp_path / "b.png", size=(10, 10), pixels={(0, 0): (0, 0, 0)})
        result = compare_png(a, b)
        assert result.total_pixels == 100
        assert result.differing_fraction == pytest.approx(0.01)

    def test_diff_image_is_written_when_asked(self, tmp_path):
        diff = tmp_path / "diff" / "d.png"
        result = compare_png(
            png(tmp_path / "a.png"),
            png(tmp_path / "b.png", pixels={(1, 1): (0, 0, 0)}),
            diff_image=diff,
        )
        assert diff.exists()
        assert result.diff_image == diff

    def test_description_is_readable_for_the_log(self, tmp_path):
        result = compare_png(
            png(tmp_path / "a.png"),
            png(tmp_path / "b.png", pixels={(1, 1): (0, 0, 0)}),
            label="G(r)",
        )
        text = result.describe()
        assert "G(r)" in text and "pixels differ" in text


class TestStructuralMismatch:
    def test_different_sizes_are_a_structural_error(self, tmp_path):
        a = png(tmp_path / "a.png", size=(40, 30))
        b = png(tmp_path / "b.png", size=(41, 30))
        with pytest.raises(VerificationError, match="Image dimensions differ"):
            compare_png(a, b)


class TestVerifyAll:
    def test_every_pair_is_reported(self, tmp_path):
        pairs = {}
        for name in ("gr", "sq", "fq"):
            expected = png(tmp_path / f"{name}_e.png")
            actual = png(tmp_path / f"{name}_a.png")
            pairs[name] = (expected, actual)
        results = verify_all(pairs)
        assert set(results) == {"gr", "sq", "fq"}
        assert all(r.matches for r in results.values())

    def test_comparison_continues_past_the_first_mismatch(self, tmp_path):
        """A partial report would hide which other pages are also wrong."""
        pairs = {
            "bad": (
                png(tmp_path / "b_e.png"),
                png(tmp_path / "b_a.png", pixels={(1, 1): (0, 0, 0)}),
            ),
            "good": (png(tmp_path / "g_e.png"), png(tmp_path / "g_a.png")),
        }
        results = verify_all(pairs, diff_dir=tmp_path / "diff")
        assert not results["bad"].matches
        assert results["good"].matches
        assert (tmp_path / "diff" / "bad.png").exists()
        assert not (tmp_path / "diff" / "good.png").exists()
