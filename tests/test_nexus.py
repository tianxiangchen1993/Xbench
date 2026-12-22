"""NeXus/HDF5 round trip: standard layout, nothing lost, recipe travels with the data."""

from __future__ import annotations

import numpy as np
import pytest

h5py = pytest.importorskip("h5py")

from xbench_core.kinds import DataKind  # noqa: E402
from xbench_core.nexus import load_nexus, save_nexus  # noqa: E402
from xbench_core.recipes import Recipe, apply_step  # noqa: E402
from xbench_core.signals import Axis, Signal, load_signal  # noqa: E402

E = np.linspace(8950.0, 9050.0, 101)


def xas_signal() -> Signal:
    return Signal(
        data=1 / (1 + np.exp(-(E - 8980) / 3)),
        axes=(Axis("energy", E, "eV"),),
        kind=DataKind.MU_NORM,
        quantity="Normalised μ(E)",
        sigma=np.full(E.size, 0.01),
        metadata={"sample_id": "Cu-foil", "label": "Cu K", "edge": "Cu K"},
        original_metadata={"header_lines": ["# Athena export", "# Test comment"]},
    )


class TestRoundTrip:
    def test_a_1d_signal_comes_back_identical(self, tmp_path):
        original = apply_step(xas_signal(), "mask_range", start=9000, stop=9002)
        loaded = load_nexus(save_nexus(tmp_path / "cu.nxs", original))["entry"]
        assert loaded.kind is DataKind.MU_NORM
        assert np.array_equal(loaded.data, original.data)
        assert np.array_equal(loaded.sigma, original.sigma)
        assert np.array_equal(loaded.mask, original.mask)
        assert loaded.axes[0].name == "energy" and loaded.axes[0].unit == "eV"
        assert loaded.quantity == "Normalised μ(E)"
        assert loaded.metadata["sample_id"] == "Cu-foil"
        assert loaded.original_metadata["header_lines"][1] == "# Test comment"

    def test_an_operando_series_keeps_both_axes(self, tmp_path):
        scans = [xas_signal().evolve(data=xas_signal().data * k) for k in (1.0, 1.1, 1.2)]
        series = Signal.stack(scans, Axis("time_on_stream", [0, 30, 60], "min"))
        loaded = load_nexus(save_nexus(tmp_path / "operando.nxs", series))["entry"]
        assert loaded.shape == (3, E.size)
        assert [a.name for a in loaded.axes] == ["time_on_stream", "energy"]
        assert loaded.axes[0].unit == "min"

    def test_several_signals_go_in_one_file(self, tmp_path):
        path = save_nexus(tmp_path / "many.nxs", {"cu": xas_signal(), "cu_x2": xas_signal()})
        assert set(load_nexus(path)) == {"cu", "cu_x2"}

    def test_the_recipe_travels_with_the_data(self, tmp_path):
        source = tmp_path / "Cu.nor"
        source.write_text("\n".join(f"{e} {1 / (1 + np.exp(-(e - 8980) / 3))}" for e in E),
                          encoding="utf-8")
        made = apply_step(apply_step(load_signal(source), "crop", start=8960, stop=9040),
                          "normalize", method="max")
        stored = load_nexus(save_nexus(tmp_path / "made.nxs", made))["entry"]

        replayed = Recipe.from_history(stored).run_file(source)
        assert np.allclose(replayed.data, made.data)
        assert stored.metadata["source_provenance"]["sha256"] == made.provenance.sha256


class TestStandardLayout:
    def test_other_nexus_tools_can_find_the_plot(self, tmp_path):
        path = save_nexus(tmp_path / "cu.nxs", apply_step(xas_signal(), "scale", factor=2))
        with h5py.File(path, "r") as f:
            entry = f[f.attrs["default"]]
            assert entry.attrs["NX_class"] == "NXentry"
            data = entry[entry.attrs["default"]]
            assert data.attrs["NX_class"] == "NXdata"
            assert data.attrs["signal"] == "data"
            assert list(data.attrs["axes"]) == ["energy"]
            assert data.attrs["energy_indices"] == 0
            assert data["energy"].attrs["units"] == "eV"
            assert "data_errors" in data
            assert entry["process/step_001"].attrs["NX_class"] == "NXnote"
            assert entry["sample/name"][()].decode() == "Cu-foil"

    def test_a_kind_from_an_unloaded_plugin_is_kept_by_name(self, tmp_path):
        path = save_nexus(tmp_path / "x.nxs", xas_signal())
        with h5py.File(path, "r+") as f:
            del f["entry/xbench/kind"]
            f["entry/xbench"].create_dataset("kind", data="xps.core")
        loaded = load_nexus(path)["entry"]
        assert loaded.kind is None
        assert loaded.metadata["unregistered_kind"] == "xps.core"

    def test_a_failed_write_leaves_no_half_file(self, tmp_path):
        target = tmp_path / "bad.nxs"
        with pytest.raises(TypeError):
            save_nexus(target, xas_signal().evolve(metadata={"thing": object()}))
        assert not target.exists()
        assert not list(tmp_path.iterdir())
