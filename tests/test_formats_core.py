"""Recognition by content: head, text tables, instrument text exports, the decision and the core hook."""

from __future__ import annotations

import zipfile

import numpy as np
import pytest

from xbench_core import kinds, plugins
from xbench_core.discovery import scan
from xbench_core.errors import DataFormatError
from xbench_core.kinds import SPECS, DataKind, Technique, classify
from xbench_core.readers import read_typed
from xbench_core.signals import load_signal
from xbench_core.units import AXIS_LABELS
from xbench_echem import register as register_echem
from xbench_formats import detect, register
from xbench_formats.base import FormatSpec, Match
from xbench_formats.head import read_head
from xbench_formats.text import column_role, decode, parse_table


@pytest.fixture(autouse=True)
def registry():
    """Undo every registration, so other tests see the core as it was."""
    members = {cls: dict(cls._members) for cls in (DataKind, Technique)}
    specs, sniffers, axes = dict(SPECS), list(kinds._SNIFFERS), dict(AXIS_LABELS)
    loaded = dict(plugins._LOADED)
    register_echem()
    register()
    yield
    kinds.unregister_content_reader()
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


def write(folder, name, text, encoding="utf-8"):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode(encoding))
    return path


def rows(x, y, sep=" "):
    return "".join(f"{a}{sep}{b}\n" for a, b in zip(x, y, strict=False))


NUMBERS = rows(range(400, 440, 4), range(10, 20))


def got(path, **kwargs):
    found = detect.identify(path, **kwargs)
    return found.status, found.kind


# ---- head and text ----------------------------------------------------------


@pytest.mark.parametrize(
    "encoding, name",
    [
        ("utf-8-sig", "utf-8-sig"),
        ("utf-16", "utf-16"),
        ("utf-8", "utf-8"),
        ("gbk", "gb18030"),
        ("latin-1", "latin-1"),
    ],
)
def test_encodings(tmp_path, encoding, name):
    text = "波长 nm\n1 2\n" if encoding != "latin-1" else "T (°)\n1 2\n"
    head = read_head(write(tmp_path, "a.txt", text, encoding))
    assert head.encoding == name and head.lines[1] == "1 2"


def test_head_of_odd_files(tmp_path):
    assert read_head(tmp_path / "missing").lines == ()
    assert read_head(write(tmp_path, "empty", "")).is_binary
    (tmp_path / "b").write_bytes(b"ab\x00\x01cd")
    assert read_head(tmp_path / "b").is_binary
    assert (
        read_head(write(tmp_path, "padded", "name: X\0\0\0\r\n1;2\r\n")).lines[0] == "name: X"
    )
    long = write(tmp_path, "long", "1 2\n" * 500)
    assert len(read_head(long).lines) == 100 and len(read_head(long).raw) == 2000
    with zipfile.ZipFile(tmp_path / "z.zip", "w") as archive:
        archive.writestr("a/b.txt", "1")
    assert read_head(tmp_path / "z.zip").zip_names == ("a/b.txt",)
    cut = write(tmp_path, "cut", "1 2\n" + "é" * 200000)
    assert read_head(cut).encoding == "utf-8"
    with pytest.raises(DataFormatError):
        decode(tmp_path / "b")


@pytest.mark.parametrize(
    "text, first",
    [
        ("300,00\t0,322\n301,00\t0,310\n", [300, 0.322]),
        ("1,5;2,5\n2,5;3,5\n", [1.5, 2.5]),
        ("10,5 20,1\n11,5 21,1\n", [10.5, 20.1]),
        ("1,2\n3,4\n", [1, 2]),
        ("1.5, 2\n2.5, 3\n", [1.5, 2]),
        ("1;2;\n3;4;\n", [1, 2]),
    ],
)
def test_delimiters_and_decimal_commas(text, first):
    assert parse_table(text).data[0].tolist() == first


@pytest.mark.parametrize(
    "text", ["1,234,5\n2,345,6\n", "300,00,0,322\n301,00,0,310\n", "1,234,5\t2\n3\t4\n"]
)
def test_undecidable_commas(text):
    with pytest.raises(DataFormatError, match="decimal points"):
        parse_table(text)


def test_titles_units_blocks_and_blank_cells():
    table = parse_table('made by\n"Wave" ;"Sample"\n[nm] ;[counts]\n\n1;2\n3;4\n5;6\n\nend\n')
    assert table.names == ["Wave", "Sample"] and table.units == ["nm", "counts"]
    assert table.data.shape == (3, 2) and len(table.notes) == 1
    table = parse_table(
        "Wavelength (nm),Abs,Wavelength (nm),Abs,\n400,1,400,2,\n401,1,,,\n,,402,3,\n"
    )
    assert table.data.shape == (3, 4) and np.isnan(table.data[2, 0]) and table.data[2, 3] == 3
    with pytest.raises(DataFormatError):
        parse_table("no numbers here\n")


@pytest.mark.parametrize(
    "title, role",
    [
        ("2Theta", "two_theta"),
        ("2θ (°)", "two_theta"),
        ("Theta", "theta"),
        ("波长 (nm)", "wavelength_nm"),
        ("Wave [nm]", "wavelength_nm"),
        ('"Wavelength nm."', "wavelength_nm"),
        ("波数", "wavenumber"),
        ("cm-1", "wavenumber"),
        ("Raman Shift", "raman_shift"),
        ("拉曼位移", "raman_shift"),
        ("结合能", "binding_energy"),
        ("化学位移", "chemical_shift"),
        ("Field [G]", "magnetic_field"),
        ("磁场", "magnetic_field"),
        ("吸光度", "absorbance"),
        ("Abs.", "absorbance"),
        ("%T", "transmittance"),
        ("透过率", "transmittance"),
        ("强度", "intensity"),
        ("time /s", "time"),
        ("intime", "unknown"),
        ("B", "unknown"),
    ],
)
def test_column_roles(title, role):
    assert column_role(title) == role


# ---- instrument text exports -------------------------------------------------


def test_vendor_text_exports(tmp_path):
    x = range(400, 410)
    avantes = write(
        tmp_path,
        "a.txt",
        "Integration time: 5\nWave ;Sample ;Dark ;Reference;Scope\n"
        "[nm] ;[counts] ;[counts] ;[counts]\n\n" + "".join(f"{v};5,5;1;9\n" for v in x),
    )
    curve = detect.load(avantes)[0]
    assert (
        curve.quantity == "Intensity (counts)"
        and curve.data[0] == 5.5
        and curve.metadata["warnings"]
    )
    ocean = write(
        tmp_path,
        "o.txt",
        "SpectraSuite Data File\n++++\n>>>>>Begin Processed Spectral Data<<<<<\n"
        + rows(x, range(10), "\t")
        + ">>>>>End Processed Spectral Data<<<<<\n",
    )
    assert got(ocean) == ("ok", "uvvis") and len(detect.load(ocean)[0].data) == 10
    craic = write(
        tmp_path, "c.txt", "Sample\nReflectance\nSciMode:IT1=1\n" + rows(x, range(10), "\t")
    )
    assert detect.load(craic)[0].quantity == "Reflectance (%)"
    cary = write(
        tmp_path,
        "cary.csv",
        "A,,B,\nWavelength (nm),Abs,Wavelength (nm),Abs\n600,1,600,2\n599,3,,\n\n[settings]\n",
    )
    curves = detect.load(cary)
    assert [c.metadata["label"] for c in curves] == ["A", "B"] and [
        c.data.size for c in curves
    ] == [2, 1]
    topspin = write(
        tmp_path, "n.txt", "# LEFT = 10.0 ppm. RIGHT = 0.0 ppm.\n#\n# SIZE = 3\n#\n1\n5\n2\n"
    )
    curve = detect.load(topspin)[0]
    assert curve.x.tolist() == [10, 5, 0] and curve.axes[0].reversed and curve.kind == "nmr"


def test_bwtek_uses_only_rows_with_shift_and_signal(tmp_path):
    path = write(
        tmp_path,
        "b.txt",
        "File Version;BWRam4.11\nlaser_wavelength;784,82\n"
        "Pixel;Wavelength;Raman Shift;Dark Subtracted #1;\n0;769,4;;5,0;\n1;770,1;-2,5;6,5;\n"
        "2;771,0;3,0;;\n3;772,0;9,0;7,0;\n",
    )
    curve = detect.load(path)[0]
    assert curve.x.tolist() == [-2.5, 9] and curve.data.tolist() == [6.5, 7]
    assert curve.metadata["laser_wavelength_nm"] == 784.82


def test_labspec_curves_and_maps(tmp_path):
    header = "#Acq. time (s)=\t1\n#Laser=\t532\n"
    assert got(write(tmp_path, "s.txt", header + NUMBERS)) == ("ok", "raman")
    first = "\t" + "\t".join(str(v) for v in range(100, 112)) + "\n"
    row = "\t".join("5" for _ in range(12)) + "\n"
    few = write(tmp_path, "few.txt", header + first + f"0\t{row}1\t{row}")
    assert len(detect.load(few)) == 2
    many = write(
        tmp_path, "many.txt", header + first + "".join(f"{i}\t{row}" for i in range(60))
    )
    assert detect.identify(many).status == "unreadable" and "map" in detect.identify(many).hint


@pytest.mark.parametrize(
    "name, text",
    [
        ("g.dta", "EXPLAIN\nTAG\tCV\n"),
        ("t.txt", "Title\n\nCurve Values:\n" + NUMBERS),
        ("m.asc", "Sourcefile\tx.qmp\nExporttime\t1\n" + NUMBERS),
        ("i.txt", "time /s\tI /mA\tE /V\n0\t0\t3\n60\t0\t3\n"),
    ],
)
def test_other_instruments_are_not_drawn(tmp_path, name, text):
    found = detect.identify(write(tmp_path, name, text))
    assert found.status == "unreadable" and "XBench does not read" in found.hint
    with pytest.raises(DataFormatError):
        detect.load(found.path)


# ---- the decision ------------------------------------------------------------


@pytest.mark.parametrize(
    "title, kind",
    [
        ("2theta intensity", "xy"),
        ("wavelength_(nm) absorbance", "uvvis"),
        ("wavenumber transmittance", "ftir"),
        ("raman_shift intensity", "raman"),
        ("binding_energy counts", "xps"),
        ("chemical_shift intensity", "nmr"),
        ("field_(mT) intensity", "epr.cw"),
    ],
)
def test_titled_tables(tmp_path, title, kind):
    path = write(tmp_path, "a.txt", title.replace(" ", "\t").replace("_", " ") + "\n" + NUMBERS)
    assert got(path) == ("ok", kind)
    assert detect.load(path)[0].kind == kind


def test_xy_is_diffraction_unless_something_else_is_said(tmp_path):
    assert got(write(tmp_path, "a.xy", NUMBERS)) == ("ok", "xy")
    other = write(tmp_path, "b.xy", "Binding Energy (eV)\tCounts\n" + NUMBERS)
    found = detect.identify(other)
    assert found.kind == "xps" and found.warnings
    assert got(write(tmp_path, "xps/c.xy", NUMBERS)) == ("ok", "xps")
    assert detect.identify(write(tmp_path, "xrd/d.xy", NUMBERS)).format.id == "suffix.xy"


def test_theta_only_warns_and_gauss_is_converted(tmp_path):
    theta = detect.identify(write(tmp_path, "a.xy", "Theta Intensity\n" + NUMBERS))
    assert theta.kind == "xy" and any("2θ" in w for w in theta.warnings)
    gauss = write(
        tmp_path, "e.txt", "Field (G)\tIntensity\n" + rows(range(3400, 3410), range(10), "\t")
    )
    assert detect.load(gauss)[0].x[0] == 340


@pytest.mark.parametrize(
    "name", ["a.xye", "a.gr", "a.sq", "a.nor", "a.chik3", "s.lorch.gr", "a.lcf"]
)
def test_specific_extensions_stay(tmp_path, name):
    path = write(tmp_path, f"raman/{name}", NUMBERS)
    assert detect.identify(path).format.id == f"suffix.{kinds.kind_for_path(path)}"


def test_chi_electrochemistry_stays(tmp_path):
    path = write(
        tmp_path,
        "cv.txt",
        "now\nCyclic Voltammetry\nInstrument Model: CHI\n\n"
        "Potential/V, Current/A\n\n" + rows(range(8), range(8), ", "),
    )
    assert got(path) == ("ok", "echem.cv")
    assert detect.load(path)[0].kind == "echem.cv"


@pytest.mark.parametrize(
    "relative, kind",
    [
        ("uv-vis/a.txt", "uvvis"),
        ("UVVis/a.csv", "uvvis"),
        ("FTIR/a.txt", "ftir"),
        ("run/ir_film.txt", "ftir"),
        ("ssNMR/a.dat", "nmr"),
        ("ESR/a.asc", "epr.cw"),
        ("Raman/a.txt", "raman"),
        ("xrd/a.txt", "xy"),
    ],
)
def test_folder_and_file_names(tmp_path, relative, kind):
    assert got(write(tmp_path, relative, NUMBERS), relative=relative) == ("ok", kind)


def test_names_need_whole_words_and_must_agree(tmp_path):
    for relative in ("first/a.txt", "iR785.txt"):
        assert got(write(tmp_path, relative, NUMBERS), relative=relative) == ("ok", "table")
    found = detect.identify(
        write(tmp_path, "xps/a_raman.txt", NUMBERS), relative="xps/a_raman.txt"
    )
    assert found.status == "ambiguous" and "XPS" in found.reason and "Raman" in found.reason


def test_unknown_and_override(tmp_path):
    assert detect.identify(write(tmp_path, "a.py", "print(1)\n" + NUMBERS)).status == "unknown"
    path = write(tmp_path, "a.txt", NUMBERS)
    assert got(path) == ("ok", "table")
    assert got(path, override="xps") == ("ok", "xps")
    assert (
        detect.load(path, detect.identify(path, override="xps"))[0].axes[0].name
        == "binding_energy"
    )
    assert detect.identify(path, override="ignore").status == "unknown"
    bruker = write(tmp_path, "b.txt", "File Version;BWRam4\n")
    assert got(bruker, override="xrd")[1] == "raman"


def test_a_failing_detector_is_no_match(tmp_path, monkeypatch):
    def boom(_head):
        raise RuntimeError("bug")

    real = detect.formats()
    monkeypatch.setattr(detect, "formats", lambda: [FormatSpec("x.boom", "boom", boom), *real])
    assert got(write(tmp_path, "a.txt", NUMBERS)) == ("ok", "table")


def test_two_equal_answers_are_ambiguous(tmp_path, monkeypatch):
    stubs = [
        FormatSpec(
            f"x.{kind}", kind, lambda _h, k=kind: Match(100, f"stub {k}", k), lambda _p: []
        )
        for kind in ("xps", "raman")
    ]
    monkeypatch.setattr(detect, "formats", lambda: stubs)
    path = write(tmp_path, "a.bin", "x")
    assert detect.identify(path).status == "ambiguous"
    assert classify(path) is None


# ---- the core hook -------------------------------------------------------------


def test_scan_read_and_load_through_the_hook(tmp_path):
    ocean = write(
        tmp_path,
        "o.txt",
        "SpectraSuite Data File\n>>>>>Begin Spectral Data<<<<<\n"
        + rows(range(400, 410), range(10), "\t"),
    )
    cary = write(
        tmp_path,
        "c.csv",
        "A,,B,\nWavelength (nm),Abs,Wavelength (nm),Abs\n600,1,600,2\n599,3,599,4\n",
    )
    write(tmp_path, "plain.txt", NUMBERS)
    write(tmp_path, "g.dta", "EXPLAIN\n")
    inventory = scan(tmp_path)
    assert inventory.groups["o"].kinds == ("uvvis",) and inventory.groups["c"].kinds == (
        "uvvis",
    )
    assert sorted(p.name for p in inventory.unrecognised) == ["g.dta", "plain.txt"]
    kind, table = read_typed(ocean)  # so the main window can preview and export it
    assert kind == "uvvis" and table.data[0].tolist() == [400, 0]
    assert "2 curves" in read_typed(cary)[1].warnings[-1]
    assert load_signal(ocean).x[0] == 400
    signal = load_signal(cary)
    assert "2 curves" in signal.original_metadata["reader_warnings"][-1]
    titled = write(tmp_path, "t.txt", "Binding Energy\tCounts\n" + NUMBERS.replace(" ", "\t"))
    assert read_typed(titled)[0] == "xps" and load_signal(titled).axes[0].reversed


def test_without_a_hook_nothing_changes(tmp_path):
    kinds.unregister_content_reader()
    path = write(
        tmp_path, "o.txt", "SpectraSuite Data File\n>>>>>Begin Spectral Data<<<<<\n" + NUMBERS
    )
    assert classify(path) is None
    assert classify(write(tmp_path, "a.gr", NUMBERS)) is DataKind.GR


def test_registering_twice_is_harmless():
    register()
    assert SPECS[DataKind("xps")].x_reversed and DataKind("epr.cw")
