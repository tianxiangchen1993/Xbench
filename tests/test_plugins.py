"""A technique added from outside core must work end to end.

The proof for phase 1 of PLATFORM_ROADMAP.md: a throw-away UV-vis plugin,
defined in this file and never mentioned in ``xbench_core``, is scanned (by
suffix and by content), read, plotted with its own axis, and loaded through a
real entry point — while the built-in kinds keep behaving exactly as before.
"""

from __future__ import annotations

import copy
import pickle
from importlib.metadata import EntryPoint

import numpy as np
import pytest

from xbench_core import kinds, plugins
from xbench_core.discovery import DEFAULT_EXCLUDES, scan
from xbench_core.kinds import (
    SPECS,
    DataKind,
    RegistrationError,
    Technique,
    kind_for_path,
    register_kind,
    register_sniffer,
    register_technique,
    sniff_kind,
    spec_for,
)
from xbench_core.models import DerivationKind, Excitation, Measurement
from xbench_core.pdf_discovery import PdfDiscoveryRejectReason, discover_pdf_inputs
from xbench_core.readers import read_typed
from xbench_core.units import AXIS_LABELS, register_axis

# --------------------------------------------------------------------------
# The plugin under test.  Entry points below point at these functions.


def _looks_like_uvvis(_path, head: str) -> float:
    first = head.splitlines()[0].lower() if head else ""
    return 0.9 if "wavelength" in first and "abs" in first else 0.0


def register_uvvis() -> None:
    register_axis("wavelength_nm", "λ", "nm")
    uvvis = register_technique("UVVIS", "UV-vis")
    kind = register_kind(
        name="UVVIS_ABS", value="uvvis.abs", technique=uvvis,
        x_axis="wavelength_nm", y_label="Absorbance", min_columns=2,
        column_names=("wavelength", "absorbance"), suffixes=(".uvabs",),
    )
    register_sniffer(kind, (".csv",), _looks_like_uvvis)


def broken_plugin() -> None:
    raise RuntimeError("this plugin is broken on purpose")


_CALLS: list[int] = []


def counting_plugin() -> None:
    _CALLS.append(1)


# --------------------------------------------------------------------------


@pytest.fixture
def registry():
    """Undo every registration a test makes, so tests stay independent."""
    members = {cls: dict(cls._members) for cls in (DataKind, Technique, DerivationKind)}
    specs, sniffers, axes = dict(SPECS), list(kinds._SNIFFERS), dict(AXIS_LABELS)
    loaded = dict(plugins._LOADED)
    yield
    for cls, before in members.items():
        for value in [v for v in cls._members if v not in before]:
            cls.unregister(value)
    SPECS.clear()
    SPECS.update(specs)
    kinds._SNIFFERS[:] = sniffers
    AXIS_LABELS.clear()
    AXIS_LABELS.update(axes)
    kinds._rebuild_suffix_map()
    plugins._LOADED.clear()
    plugins._LOADED.update(loaded)


def _write(path, rows, header=None):
    lines = [header] if header else []
    lines += [",".join(f"{v:g}" for v in row) for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


SPECTRUM = [(200 + 5 * i, round(np.exp(-((i - 20) / 6) ** 2), 4)) for i in range(40)]


class TestOpenEnumKeepsEnumBehaviour:
    """What the rest of the code relied on from StrEnum."""

    def test_lookup_identity_and_string_equality(self):
        assert DataKind("gr") is DataKind.GR
        assert DataKind(DataKind.GR) is DataKind.GR
        assert DataKind["GR"] is DataKind.GR
        assert DataKind.GR == "gr" and hash(DataKind.GR) == hash("gr")
        assert {DataKind.GR: 1}["gr"] == 1       # a kind back from Qt/JSON
        assert f"{DataKind.GR}" == "gr" and DataKind.GR.value == "gr"
        assert "gr" in DataKind and "nope" not in DataKind

    def test_unknown_values_are_refused_like_an_enum(self):
        with pytest.raises(ValueError):
            DataKind("not-a-kind")
        with pytest.raises(KeyError):
            DataKind["NOT_A_KIND"]

    def test_iteration_keeps_registration_order(self):
        assert [kind.value for kind in DataKind][:5] == ["xye", "iq", "sq", "fq", "gr"]
        assert len(DataKind) == 16
        assert [t.value for t in Technique] == ["XAS", "XRD", "ND", "TotalScattering"]

    def test_pickle_and_copy_keep_identity(self):
        assert pickle.loads(pickle.dumps(DataKind.FGR)) is DataKind.FGR
        assert copy.deepcopy(DataKind.SQ) is DataKind.SQ

    def test_match_by_class(self):
        match DataKind.GR:
            case DataKind() as kind:
                assert kind is DataKind.GR
            case _:
                pytest.fail("DataKind() pattern did not match a member")


class TestRegistration:
    def test_a_registered_kind_is_reachable_every_way(self, registry):
        register_uvvis()
        kind = DataKind.UVVIS_ABS
        assert DataKind("uvvis.abs") is kind
        assert spec_for(kind).technique is Technique("UV-vis")
        assert kind_for_path("S1.UVABS") is kind
        assert AXIS_LABELS["wavelength_nm"] == ("λ", "nm")

    def test_registering_twice_is_harmless(self, registry):
        register_uvvis()
        register_uvvis()
        assert [k for k in DataKind if k == "uvvis.abs"] == [DataKind.UVVIS_ABS]

    def test_a_suffix_cannot_be_claimed_twice(self, registry):
        with pytest.raises(RegistrationError, match="GR"):
            register_kind(
                name="OTHER_GR", value="other.gr", technique=Technique.XRD,
                x_axis="r", y_label="", min_columns=2, suffixes=(".gr",),
            )
        assert "other.gr" not in DataKind

    def test_a_value_cannot_change_its_name(self, registry):
        with pytest.raises(RegistrationError):
            DataKind.register("SOMETHING_ELSE", "gr")

    def test_unknown_axis_and_technique_are_refused(self, registry):
        with pytest.raises(RegistrationError, match="register_axis"):
            register_kind(
                name="X", value="x.kind", technique=Technique.XRD,
                x_axis="no_such_axis", y_label="", min_columns=2, suffixes=(".xk",),
            )
        with pytest.raises(ValueError):
            register_kind(
                name="X", value="x.kind", technique="NoSuchTechnique",
                x_axis="r", y_label="", min_columns=2, suffixes=(".xk",),
            )

    def test_a_kind_nothing_could_match_is_refused(self, registry):
        with pytest.raises(RegistrationError, match="no suffixes"):
            register_kind(
                name="X", value="x.kind", technique=Technique.XRD,
                x_axis="r", y_label="", min_columns=2,
            )

    def test_an_axis_cannot_be_redefined(self, registry):
        from xbench_core.errors import UnitError

        with pytest.raises(UnitError):
            register_axis("q", "Q", "nm⁻¹")
        register_axis("q", "Q", "Å⁻¹")          # identical: fine

    def test_derivation_kinds_are_open_too(self, registry):
        kind = DerivationKind.register("XPS_PEAK_FIT", "XPSPeakFit")
        assert DerivationKind("XPSPeakFit") is kind
        assert DerivationKind.RIETVELD == "RietveldRefinement"


class TestSniffing:
    def test_content_decides_a_generic_suffix(self, registry, tmp_path):
        register_uvvis()
        yes = _write(tmp_path / "S2.csv", SPECTRUM, "Wavelength (nm),Absorbance")
        no = _write(tmp_path / "log.csv", [(1, 2)], "time,temperature")
        assert kind_for_path(yes) is None               # the name alone says nothing
        assert sniff_kind(yes) is DataKind.UVVIS_ABS
        assert sniff_kind(no) is None

    def test_no_sniffer_means_the_file_is_never_opened(self, tmp_path):
        missing = tmp_path / "does-not-exist.csv"
        assert sniff_kind(missing) is None               # would raise if opened

    def test_a_broken_sniffer_does_not_break_the_scan(self, registry, tmp_path):
        register_uvvis()

        def explode(_path, _head):
            raise RuntimeError("bad plugin")

        register_sniffer(DataKind.UVVIS_ABS, (".csv",), explode)
        path = _write(tmp_path / "S2.csv", SPECTRUM, "Wavelength (nm),Absorbance")
        assert sniff_kind(path) is DataKind.UVVIS_ABS    # the good sniffer still wins


class TestEndToEnd:
    def test_scan_read_and_plot_a_plugin_technique(self, registry, tmp_path):
        register_uvvis()
        _write(tmp_path / "S1.uvabs", SPECTRUM)
        _write(tmp_path / "S2.csv", SPECTRUM, "Wavelength (nm),Absorbance")
        _write(tmp_path / "log.csv", [(1, 2)], "time,temperature")
        (tmp_path / "S1.gr").write_text(
            "\n".join(f"{i * 0.1:.2f} {np.sin(i):.4f}" for i in range(30)) + "\n",
            encoding="utf-8",
        )

        inventory = scan(tmp_path, excludes=DEFAULT_EXCLUDES)

        uvvis = Technique("UV-vis")
        assert uvvis in inventory.groups["S1"].techniques
        assert inventory.groups["S1"].is_multi_technique       # UV-vis + G(r)
        assert inventory.groups["S2"].kinds == (DataKind.UVVIS_ABS,)
        assert [p.name for p in inventory.unrecognised] == ["log.csv"]
        assert set(inventory.filtered({uvvis}).groups) == {"S1", "S2"}

        kind, table = read_typed(tmp_path / "S2.csv")
        assert kind is DataKind.UVVIS_ABS
        assert table.n_rows == len(SPECTRUM) and table.n_columns == 2

        pytest.importorskip("matplotlib")
        from xbench_origin.style import Role
        from xbench_plot import Curve, build_figure

        x, y = table.xy()
        figure = build_figure(kind, [Curve(label="S2", x=x, y=y, role=Role.SERIES)])
        axes = figure.axes[0]
        assert axes.get_xlabel() == "λ (nm)"
        assert axes.get_ylabel() == "Absorbance"
        assert not axes.xaxis_inverted()

    def test_a_reversed_axis_is_drawn_high_to_low(self, registry):
        pytest.importorskip("matplotlib")
        from xbench_origin.style import Role
        from xbench_plot import Curve, build_figure

        register_axis("binding_energy", "Binding energy", "eV")
        xps = register_technique("XPS", "XPS")
        kind = register_kind(
            name="XPS_CORE", value="xps.core", technique=xps, x_axis="binding_energy",
            y_label="Intensity (a.u.)", min_columns=2, suffixes=(".xpscore",),
            x_reversed=True,
        )
        x = np.linspace(280, 295, 50)
        figure = build_figure(kind, [Curve(label="C 1s", x=x, y=np.exp(-(x - 285) ** 2),
                                           role=Role.SERIES)])
        assert figure.axes[0].xaxis_inverted()

    def test_the_pdf_workbench_skips_plugin_files_instead_of_crashing(
        self, registry, tmp_path
    ):
        register_uvvis()
        path = _write(tmp_path / "S1.uvabs", SPECTRUM)
        result = discover_pdf_inputs([path], excludes=DEFAULT_EXCLUDES)
        assert not result.accepted
        assert [r.reason for r in result.rejected] == [PdfDiscoveryRejectReason.UNSUPPORTED]

    def test_a_measurement_needs_no_xray_probe(self):
        measurement = Measurement(
            Technique.XAS,
            excitations=[Excitation("spectrometer_frequency", 400.13, "MHz")],
        )
        assert measurement.probe is None
        assert measurement.excitations[0].unit == "MHz"


class TestPluginLoading:
    def _point(self, name, target):
        return EntryPoint(name=name, value=target, group=plugins.ENTRY_POINT_GROUP)

    def test_an_entry_point_registers_its_technique(self, registry):
        results = plugins.load_plugins(
            discovered=[self._point("uvvis", "test_plugins:register_uvvis")]
        )
        assert [r.ok for r in results] == [True]
        assert "uvvis.abs" in DataKind

    def test_a_broken_plugin_is_reported_not_raised(self, registry):
        results = plugins.load_plugins(discovered=[
            self._point("broken", "test_plugins:broken_plugin"),
            self._point("missing", "no_such_module_xyz:register"),
            self._point("uvvis", "test_plugins:register_uvvis"),
        ])
        by_name = {r.name: r for r in results}
        assert not by_name["broken"].ok and "broken on purpose" in by_name["broken"].error
        assert not by_name["missing"].ok and "ModuleNotFoundError" in by_name["missing"].error
        assert by_name["uvvis"].ok                   # the others still load
        assert "Load failed" in by_name["broken"].describe()

    def test_loading_again_does_not_register_again(self, registry):
        _CALLS.clear()
        point = self._point("counting", "test_plugins:counting_plugin")
        plugins.load_plugins(discovered=[point])
        plugins.load_plugins(discovered=[point])
        assert _CALLS == [1]
        assert [r.name for r in plugins.loaded_plugins()].count("counting") == 1

    def test_no_installed_plugins_is_fine(self, registry, monkeypatch):
        monkeypatch.setattr(plugins, "entry_points", lambda group: [])
        assert plugins.load_plugins() == []
