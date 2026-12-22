"""Signal (N-D data with history) and recipes (named, versioned, replayable steps).

Phase 2 of PLATFORM_ROADMAP.md.  The properties that matter scientifically:
nothing is changed in place, σ and masks survive or are explicitly reported as
not surviving, and a recipe rebuilt from any result reproduces it exactly.
"""

from __future__ import annotations

import numpy as np
import pytest

from xbench_core import recipes
from xbench_core.errors import RecipeError
from xbench_core.kinds import DataKind
from xbench_core.models import Dataset
from xbench_core.recipes import Recipe, RecipeStep, apply_step, register_step
from xbench_core.signals import Axis, Signal, load_signal

R = np.linspace(0.5, 20.0, 196)
GR = np.sin(3 * R) * np.exp(-R / 8)


def gr_signal(**overrides) -> Signal:
    fields = dict(
        data=GR, axes=(Axis("r", R, "Å"),), kind=DataKind.GR, quantity="G(r) (Å⁻²)",
        metadata={"label": "S1", "qmax": 20.0},
    )
    fields.update(overrides)
    return Signal(**fields)


def write_gr(path, x=R, y=GR):
    path.write_text("\n".join(f"{a:.6f} {b:.6f}" for a, b in zip(x, y, strict=True)) + "\n",
                    encoding="utf-8")
    return path


class TestSignal:
    def test_shape_is_checked_against_the_axes(self):
        with pytest.raises(ValueError, match="dimension"):
            Signal(data=np.zeros((3, 4)), axes=(Axis("t", np.arange(3)),))
        with pytest.raises(ValueError, match="has 5 values"):
            Signal(data=np.zeros(4), axes=(Axis("x", np.arange(5)),))
        with pytest.raises(ValueError, match="sigma shape"):
            Signal(data=np.zeros(4), axes=(Axis("x", np.arange(4)),), sigma=np.zeros(3))

    def test_arrays_cannot_be_changed_behind_the_signals_back(self):
        source = GR.copy()
        signal = gr_signal(data=source)
        source[0] = 999.0                      # the caller's array is copied
        assert signal.data[0] != 999.0
        with pytest.raises(ValueError):
            signal.data[0] = 1.0               # and the signal's own is read-only

    def test_axes_by_name_or_position(self):
        signal = Signal(np.zeros((3, 4)), (Axis("time", np.arange(3), "min"),
                                           Axis("energy", np.arange(4), "eV")))
        assert signal.axis("energy").unit == "eV"
        assert signal.axis(-1).name == "energy" and signal.axis_index("time") == 0
        with pytest.raises(KeyError, match="energy"):
            signal.axis("wavelength")

    def test_the_dataset_bridge_is_lossless(self):
        dataset = Dataset(kind=DataKind.XYE, x=R, y=GR, sigma=np.full(R.size, 0.1),
                          params={"qmax": 25.0}, label="S1")
        back = Signal.from_dataset(dataset).to_dataset()
        assert back.kind is DataKind.XYE and back.label == "S1"
        assert np.array_equal(back.x, dataset.x) and np.array_equal(back.y, dataset.y)
        assert np.array_equal(back.sigma, dataset.sigma) and back.params == {"qmax": 25.0}

    def test_masked_points_are_dropped_not_kept_when_leaving_signal(self):
        masked = apply_step(gr_signal(), "mask_range", start=5.0, stop=6.0)
        dataset = masked.to_dataset()
        assert dataset.x.size == R.size - int(np.sum((R >= 5) & (R <= 6)))
        assert not np.any((dataset.x >= 5) & (dataset.x <= 6))

    def test_stack_builds_an_operando_series(self):
        scans = [gr_signal(data=GR * k, metadata={"label": f"t{k}"}) for k in (1, 2, 3)]
        series = Signal.stack(scans, Axis("time_on_stream", [0, 10, 20], "min"))
        assert series.shape == (3, R.size)
        assert [a.name for a in series.axes] == ["time_on_stream", "r"]
        assert series.metadata["stacked_from"] == ["t1", "t2", "t3"]

    def test_stack_refuses_misaligned_grids(self):
        other = gr_signal(axes=(Axis("r", R + 0.01, "Å"),))
        with pytest.raises(ValueError, match="interpolate"):
            Signal.stack([gr_signal(), other], Axis("t", [0, 1]))

    def test_load_signal_reads_a_file_with_its_kind_and_provenance(self, tmp_path):
        signal = load_signal(write_gr(tmp_path / "S1-qmax20.gr"))
        assert signal.kind is DataKind.GR and signal.axes[0].name == "r"
        assert signal.axes[0].unit == "Å" and signal.quantity.startswith("G(r)")
        assert np.allclose(signal.data, GR, atol=1e-6)
        assert signal.provenance is not None and len(signal.provenance.sha256) == 64

    def test_load_signal_takes_sigma_only_where_the_kind_says(self, tmp_path):
        path = tmp_path / "p.xye"
        path.write_text("10 100 5\n11 120 6\n12 90 4\n", encoding="utf-8")
        signal = load_signal(path)
        assert np.array_equal(signal.sigma, [5, 6, 4])
        fgr = tmp_path / "fit.fgr"
        fgr.write_text("1 0.1 0.2 -0.1\n2 0.3 0.25 0.05\n", encoding="utf-8")
        fit = load_signal(fgr)
        assert fit.sigma is None                       # column 3 of .fgr is Gobs, not σ
        assert set(fit.original_metadata["extra_columns"]) == {"gobs", "gdiff"}


class TestSteps:
    def test_crop_keeps_sigma_and_mask_aligned(self):
        signal = gr_signal(sigma=np.full(R.size, 0.2), mask=R > 19)
        cropped = apply_step(signal, "crop", start=2.0, stop=19.5)
        assert cropped.x.min() >= 2.0 and cropped.x.max() <= 19.5
        assert cropped.sigma.shape == cropped.data.shape == cropped.mask.shape
        assert cropped.mask.sum() == np.sum((R > 19) & (R <= 19.5))

    def test_crop_that_keeps_nothing_is_an_error(self):
        with pytest.raises(RecipeError, match="keeps no points"):
            apply_step(gr_signal(), "crop", start=100, stop=200)

    def test_normalize_scales_sigma_and_says_how(self):
        signal = gr_signal(sigma=np.full(R.size, 0.1))
        result = apply_step(signal, "normalize", method="max")
        peak = GR.max()
        assert np.isclose(result.data.max(), 1.0)
        assert np.allclose(result.sigma, 0.1 / peak)
        assert "treated as exact" in result.history[-1].notes[0]

    def test_normalize_ignores_masked_points(self):
        spike = GR.copy()
        spike[10] = 50.0                                  # a glitch
        masked = apply_step(gr_signal(data=spike), "mask_range", start=R[10], stop=R[10])
        result = apply_step(masked, "normalize", method="max")
        assert result.mask[10] and result.mask.sum() == 1
        # The glitch did not set the scale: the real data still peak at 1.
        assert np.isclose(result.data[~result.mask].max(), 1.0)

    def test_derivative_drops_sigma_out_loud(self):
        result = apply_step(gr_signal(sigma=np.ones(R.size)), "derivative")
        assert result.sigma is None
        assert "not propagated" in result.history[-1].notes[0]
        assert result.quantity.startswith("d[")

    def test_interpolate_never_extrapolates(self):
        result = apply_step(gr_signal(), "interpolate", start=0.0, stop=21.0, step=0.5)
        assert np.isnan(result.data[0]) and np.isnan(result.data[-1])
        inside = (result.x >= R.min()) & (result.x <= R.max())
        assert np.all(np.isfinite(result.data[inside]))

    def test_interpolate_then_stack_then_average(self):
        a = gr_signal()
        b = gr_signal(axes=(Axis("r", R + 0.013, "Å"),), data=GR * 1.1)
        grid = dict(start=1.0, stop=19.0, step=0.1)
        series = Signal.stack([apply_step(a, "interpolate", **grid),
                               apply_step(b, "interpolate", **grid)],
                              Axis("scan", [1, 2]))
        mean = apply_step(series, "average", axis="scan")
        assert mean.ndim == 1 and mean.axes[0].name == "r"
        assert mean.sigma is not None and "scatter" in mean.history[-1].notes[0]
        assert mean.metadata["averaged_over"] == "scan"

    def test_average_propagates_input_sigma(self):
        series = Signal(np.ones((4, 5)), (Axis("scan", np.arange(4)), Axis("x", np.arange(5))),
                        sigma=np.full((4, 5), 0.2))
        mean = apply_step(series, "average", axis="scan")
        assert np.allclose(mean.sigma, 0.2 / 2)          # sqrt(4·0.04)/4
        assert mean.history[-1].notes == ()


class TestRecipes:
    def test_every_step_is_recorded_with_its_parameters(self):
        cropped = apply_step(gr_signal(), "crop", start=1, stop=15)
        result = apply_step(cropped, "scale", factor=2)
        assert [h.step for h in result.history] == ["crop", "scale"]
        assert result.history[0].parameters == {"start": 1, "stop": 15}
        assert result.history[0].version == "1" and result.history[0].xbench_version

    def test_the_input_signal_is_never_modified(self):
        signal = gr_signal()
        apply_step(signal, "scale", factor=3)
        assert signal.history == () and np.array_equal(signal.data, GR)

    def test_a_recipe_rebuilt_from_a_result_reproduces_it(self, tmp_path):
        path = write_gr(tmp_path / "S1.gr")
        original = load_signal(path)
        made = original
        for name, params in [("crop", {"start": 1.5, "stop": 18}),
                             ("mask_range", {"start": 7, "stop": 7.5}),
                             ("normalize", {"method": "area"}),
                             ("offset", {"value": 0.25})]:
            made = apply_step(made, name, **params)

        recipe = Recipe.from_history(made, name="S1 G(r)")
        replayed = recipe.run_file(path)
        assert np.array_equal(replayed.data, made.data)
        assert np.array_equal(replayed.mask, made.mask)
        assert [h.step for h in replayed.history] == [h.step for h in made.history]

    @pytest.mark.parametrize("suffix", [".json", ".yaml"])
    def test_recipes_round_trip_through_files(self, tmp_path, suffix):
        if suffix == ".yaml":
            pytest.importorskip("yaml")
        recipe = Recipe(
            steps=(RecipeStep("crop", {"start": 1, "stop": 10}, "1"),
                   RecipeStep("normalize", {"method": "minmax"})),
            name="demo", description="From 1 to 10 Å",
        )
        loaded = Recipe.load(recipe.save(tmp_path / f"demo{suffix}"))
        assert loaded == recipe

    def test_parameters_are_stored_exactly_as_they_will_replay(self):
        result = apply_step(gr_signal(), "crop", start=np.float64(1.0), stop=(12.0))
        assert type(result.history[0].parameters["start"]) is float

    def test_unknown_steps_and_bad_parameters_fail_clearly(self):
        with pytest.raises(RecipeError, match="registered steps: .*crop"):
            apply_step(gr_signal(), "no_such_step")
        with pytest.raises(RecipeError, match="factr"):
            apply_step(gr_signal(), "scale", factr=2)
        with pytest.raises(RecipeError, match="JSON"):
            apply_step(gr_signal(), "scale", factor=object())

    def test_a_changed_step_version_refuses_to_replay(self):
        recipe = Recipe(steps=(RecipeStep("scale", {"factor": 2}, version="0"),))
        with pytest.raises(RecipeError, match="version"):
            recipe.run(gr_signal())
        assert np.allclose(recipe.run(gr_signal(), strict=False).data, 2 * GR)

    def test_plugins_register_steps_the_same_way(self):
        @register_step("test.flip", version="2")
        def flip(signal: Signal) -> Signal:
            return signal.evolve(data=-signal.data)

        try:
            result = apply_step(gr_signal(), "test.flip")
            assert np.array_equal(result.data, -GR) and result.history[0].version == "2"
            with pytest.raises(ValueError, match="already registered"):
                register_step("crop")(flip)
        finally:
            recipes._STEPS.pop("test.flip", None)

    def test_a_step_must_return_a_signal(self):
        @register_step("test.bad")
        def bad(signal: Signal):
            return signal.data

        try:
            with pytest.raises(RecipeError, match="not a Signal"):
                apply_step(gr_signal(), "test.bad")
        finally:
            recipes._STEPS.pop("test.bad", None)
