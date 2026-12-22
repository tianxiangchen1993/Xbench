"""JCAMP-DX, binary optical and EPR readers, on small synthetic files made here."""

from __future__ import annotations

import base64
import contextlib
import struct
from pathlib import Path

import numpy as np
import pytest

from xbench_core import kinds, plugins
from xbench_core.errors import DataFormatError
from xbench_core.kinds import SPECS, DataKind, Technique
from xbench_core.units import AXIS_LABELS
from xbench_formats import epr, jcamp, optical, plugin
from xbench_formats.head import read_head

FORMATS = {s.id: s for s in jcamp.FORMATS + optical.FORMATS + epr.FORMATS}


@pytest.fixture(autouse=True)
def _isolated_registry():
    members = {cls: dict(cls._members) for cls in (DataKind, Technique)}
    specs, sniffers, axes = dict(SPECS), list(kinds._SNIFFERS), dict(AXIS_LABELS)
    loaded, content = dict(plugins._LOADED), kinds._CONTENT
    plugin.register()
    yield
    for cls, before in members.items():
        for value in [v for v in cls._members if v not in before]:
            cls.unregister(value)
    SPECS.clear()
    SPECS.update(specs)
    kinds._SNIFFERS[:] = sniffers
    kinds._CONTENT = content
    AXIS_LABELS.clear()
    AXIS_LABELS.update(axes)
    plugins._LOADED.clear()
    plugins._LOADED.update(loaded)


def write(folder: Path, name: str, content) -> Path:
    path = folder / name
    path.write_bytes(content.encode("latin-1") if isinstance(content, str) else content)
    return path


def matches(path: Path) -> dict:
    head = read_head(path)
    return {key: m for key, s in FORMATS.items() if (m := s.detect(head)) is not None}


def read(path: Path, expected: str):
    found = matches(path)
    assert list(found) == [expected], found
    assert not found[expected].hint, found[expected].hint
    return FORMATS[expected].read(path)


def refused(path: Path, expected: str, word: str) -> None:
    """Either the detector gives the hint or the reader says it."""
    match = matches(path)[expected]
    if match.hint:
        assert word in match.hint
        return
    with pytest.raises(DataFormatError, match=word):
        FORMATS[expected].read(path)


def damaged(path: Path, expected: str, data: bytes) -> None:
    """Every truncation and a spread of corrupted bytes either reads or raises DataFormatError."""
    rng = np.random.default_rng(1)
    variants = [data[:n] for n in range(0, len(data), max(1, len(data) // 60))]
    for _ in range(150):
        copy = bytearray(data)
        for at in rng.integers(0, len(copy), 4):
            copy[at] = int(rng.integers(0, 256))
        variants.append(bytes(copy))
    for variant in variants:
        path.write_bytes(variant)
        head = read_head(path)
        for spec in FORMATS.values():
            spec.detect(head)
        with contextlib.suppress(DataFormatError):
            FORMATS[expected].read(path)


# ---- JCAMP-DX ---------------------------------------------------------------


def jdx(body: str, data_type="INFRARED SPECTRUM", xunits="1/CM", yunits="ABSORBANCE") -> str:
    kind = f"##DATA TYPE={data_type}\n" if data_type else ""
    return f"##TITLE=s\n##JCAMP-DX=4.24\n{kind}##XUNITS={xunits}\n##YUNITS={yunits}\n{body}##END=\n"


def table(rows: str, n=5, first=1, last=5, extra="") -> str:
    head = f"##FIRSTX={first}\n##LASTX={last}\n##NPOINTS={n}\n{extra}"
    return f"{head}##XYDATA=(X++(Y..Y))\n{rows}\n"


@pytest.mark.parametrize(
    "rows",
    [
        "1 10 11 12\n4 13 14",  # AFFN
        "1+10+11+12\n4+13+14",  # PAC
        "1A0A1A2\n4A3A4",  # SQZ
        "1A0JJ\n3A2JJ",  # DIF with its check value
        "1A0JT\n3A2JT",  # DIF DUP
    ],
)
def test_compressed_forms_give_the_same_values(tmp_path, rows):
    signal = read(write(tmp_path, "a.jdx", jdx(table(rows))), "jcamp.dx")[0]
    assert signal.data.tolist() == [10, 11, 12, 13, 14]
    assert signal.x.tolist() == [1, 2, 3, 4, 5]
    assert (
        signal.kind == "ftir"
        and signal.axes[0].name == "wavenumber"
        and signal.axes[0].reversed
    )
    assert signal.quantity == "Absorbance" and signal.metadata["warnings"] == []


def test_dif_check_failure_is_refused(tmp_path):
    with pytest.raises(DataFormatError, match="difference check"):
        read(write(tmp_path, "a.jdx", jdx(table("1A0JJ\n3A9JJ"))), "jcamp.dx")


def test_factors_descending_x_and_wrong_npoints(tmp_path):
    rows = "50 1 2 3\n20 4 5"
    text = jdx(table(rows, n=7, first=500, last=100, extra="##XFACTOR=10\n##YFACTOR=0.5\n"))
    signal = read(write(tmp_path, "a.jdx", text), "jcamp.dx")[0]
    assert signal.x.tolist() == [100, 200, 300, 400, 500]
    assert signal.data.tolist() == [2.5, 2, 1.5, 1, 0.5]
    assert any("7 points" in w for w in signal.metadata["warnings"])


def test_x_comes_from_the_lines_when_firstx_is_wrong(tmp_path):
    signal = read(
        write(tmp_path, "a.jdx", jdx(table("1 1 2 3\n4 4 5", first=100, last=200))), "jcamp.dx"
    )[0]
    assert np.allclose(signal.x, [1, 2, 3, 4, 5])
    assert any("disagree" in w for w in signal.metadata["warnings"])


def test_xy_pairs_decimal_commas_and_percent_transmittance(tmp_path):
    body = "##FIRSTX=400,5\n##XYPOINTS=(XY..XY)\n400,5, 90,1\n401,5, 91,2\n"
    signal = read(write(tmp_path, "a.dx", jdx(body, yunits="%T")), "jcamp.dx")[0]
    assert signal.x.tolist() == [400.5, 401.5] and signal.data.tolist() == [90.1, 91.2]
    assert signal.quantity == "Transmittance (%)"


def test_bare_rows_without_a_table_label(tmp_path):
    signal = read(
        write(
            tmp_path,
            "a.txt",
            "##TITLE=x\n##DATA TYPE=INFRARED SPECTRUM\n##XUNITS=1/CM\n"
            "##YUNITS=%T\n400 \t81\n402 \t82\n",
        ),
        "jcamp.dx",
    )[0]
    assert signal.data.tolist() == [81, 82]


def test_compound_file_gives_one_curve_per_block_and_skips_peak_tables(tmp_path):
    block = jdx("##XYPOINTS=(XY..XY)\n1,2 3,4\n", "UV/VIS SPECTRUM", "nm")
    peaks = jdx("##PEAK TABLE=(XY..XY)\n1,2\n", "NMR SPECTRUM", "PPM")
    text = f"##TITLE=link\n##DATA TYPE=LINK\n{block}{block}{peaks}##END=\n"
    curves = read(write(tmp_path, "c.jdx", text), "jcamp.dx")
    assert [c.kind.value for c in curves] == ["uvvis", "uvvis"] and curves[0].label == "s"
    many = f"##TITLE=link\n##DATA TYPE=LINK\n{block * 41}##END=\n"
    with pytest.raises(DataFormatError, match="41 spectra"):
        FORMATS["jcamp.dx"].read(write(tmp_path, "many.jdx", many))


def test_nmr_hz_uses_observe_frequency_and_shift_reference(tmp_path):
    extra = "##.OBSERVE FREQUENCY=100\n##.OBSERVE NUCLEUS=^13C\n##.SHIFT REFERENCE=INTERNAL, TMS, 1, 9\n"
    body = table("500 1 2 3\n200 4 5", first=500, last=100, extra=extra)
    signal = read(
        write(tmp_path, "n.jdx", jdx(body, "NMR SPECTRUM", "HZ", "ARBITRARY UNITS")), "jcamp.dx"
    )[0]
    assert np.allclose(signal.x, [5, 6, 7, 8, 9])
    assert (
        signal.kind == "nmr" and signal.metadata["nucleus"] == "13C" == signal.metadata["group"]
    )
    plain = jdx(
        table("500 1 2 3\n200 4 5", first=500, last=100, extra="##.OBSERVE FREQUENCY=100\n"),
        "NMR SPECTRUM",
        "HZ",
    )
    signal = read(write(tmp_path, "m.jdx", plain), "jcamp.dx")[0]
    assert (
        np.allclose(signal.x, [1, 2, 3, 4, 5])
        and "shift reference" in signal.metadata["warnings"][0]
    )


def test_ntuples_takes_the_real_page(tmp_path):
    text = (
        "##TITLE=n\n##JCAMP-DX=5.0\n##DATA TYPE=NMR SPECTRUM\n##.OBSERVE FREQUENCY=100\n"
        "##NTUPLES=NMR SPECTRUM\n##SYMBOL=X, R, I\n##UNITS=HZ, ARBITRARY UNITS, ARBITRARY UNITS\n"
        "##VAR_DIM=3, 3, 3\n##FIRST=300, 1, 7\n##LAST=100, 3, 9\n##FACTOR=1, 2, 1\n"
        "##PAGE=N=1\n##DATA TABLE=(X++(R..R)), XYDATA\n300 1 2 3\n"
        "##PAGE=N=2\n##DATA TABLE=(X++(I..I)), XYDATA\n300 7 8 9\n##END NTUPLES=NMR SPECTRUM\n##END=\n"
    )
    signal = read(write(tmp_path, "n.dx", text), "jcamp.dx")[0]
    assert np.allclose(signal.x, [1, 2, 3]) and signal.data.tolist() == [6, 4, 2]


@pytest.mark.parametrize(
    ("data_type", "xunits", "kind", "axis", "x"),
    [
        ("INFRARED SPECTRUM", "MICROMETERS", "ftir", "wavenumber", [2500, 5000]),
        ("UV/VIS SPECTRUM", "MICROMETERS", "uvvis", "wavelength_nm", [2000, 4000]),
        ("UV-VISIBLE SPECTRUM", "1/CM", "uvvis", "wavelength_nm", [2.5e6, 5e6]),
        ("RAMAN SPECTRUM", "1/CM", "raman", "raman_shift", [2, 4]),
        ("X-RAY DIFFRACTION", "2THETA", "xy", "two_theta", [2, 4]),
        (None, "NANOMETERS", "uvvis", "wavelength_nm", [2, 4]),
        (None, "1/CM", "ftir", "wavenumber", [2, 4]),
    ],
)
def test_data_type_or_units_decide_the_technique(tmp_path, data_type, xunits, kind, axis, x):
    text = jdx("##XYPOINTS=(XY..XY)\n2,1 4,1\n", data_type, xunits)
    signal = read(write(tmp_path, "a.jdx", text), "jcamp.dx")[0]
    assert (signal.kind.value, signal.axes[0].name) == (kind, axis)
    assert np.allclose(signal.x, x)


@pytest.mark.parametrize(
    "data_type",
    [
        "MASS SPECTRUM",
        "GAS CHROMATOGRAPH",
        "INFRARED PEAK TABLE",
        "INFRARED INTERFEROGRAM",
        "NMR FID",
        "nD NMR SPECTRUM",
        "EPR SPECTRUM",
        "X-RAY DIFFRACTION",
        None,
    ],
)
def test_other_jcamp_types_are_only_hinted(tmp_path, data_type):
    units = "M/Z" if data_type is None else "1/CM"
    path = write(tmp_path, "a.jdx", jdx("##XYPOINTS=(XY..XY)\n2,1 4,1\n", data_type, units))
    assert matches(path)["jcamp.dx"].hint
    with pytest.raises(DataFormatError):
        FORMATS["jcamp.dx"].read(path)


@pytest.mark.parametrize("title", ["Parameter file, TopSpin 4.1", "Audit trail, TOPSPIN"])
def test_topspin_files_are_left_to_nmr(tmp_path, title):
    assert not matches(
        write(tmp_path, "acqus", f"##TITLE= {title}\n##JCAMPDX= 5.0\n##$SF= 100\n##END=\n")
    )


def test_damaged_jcamp(tmp_path):
    text = jdx(table("1A0JT\n3A2JT")).encode()
    damaged(tmp_path / "a.jdx", "jcamp.dx", text)
    with pytest.raises(DataFormatError):
        FORMATS["jcamp.dx"].read(write(tmp_path, "bomb.jdx", jdx(table("1A0Js999999999"))))


# ---- Galactic SPC -----------------------------------------------------------


def spc(
    order="<",
    flags=0,
    xtype=1,
    ytype=2,
    exponent=4,
    ys=((1, 2, 4),),
    x=None,
    exper=0,
    sub_exponents=None,
    comment=b"",
    labels=b"",
) -> bytes:
    n = len(ys[0])
    version = 0x4B if order == "<" else 0x4C
    head = bytearray(512)
    struct.pack_into(
        order + "BBBbiddiBB",
        head,
        0,
        flags,
        version,
        exper,
        exponent,
        n,
        400.0,
        600.0,
        len(ys),
        xtype,
        ytype,
    )
    head[88 : 88 + len(comment)] = comment
    head[218 : 218 + len(labels)] = labels
    out = bytes(head)
    if flags & 0x80 and not flags & 0x40:
        out += np.array(x, order + "f4").tobytes()
    for i, y in enumerate(ys):
        e = (sub_exponents or [exponent] * len(ys))[i]
        sub = bytearray(32)
        struct.pack_into(order + "BbHf", sub, 0, 0, e, i, float(i))
        struct.pack_into(order + "i", sub, 16, n)
        out += bytes(sub)
        if flags & 0x40:
            out += np.array(x, order + "f4").tobytes()
        used = e if flags & 4 else exponent
        if used == -128:
            out += np.array(y, order + "f4").tobytes()
        else:
            bits = 16 if flags & 1 else 32
            stored = order + ("i2" if flags & 1 else "i4")
            out += (np.array(y) * 2.0 ** (bits - used)).astype(stored).tobytes()
    return out


@pytest.mark.parametrize(
    ("order", "flags", "exponent"),
    [("<", 0, 4), (">", 0, 4), ("<", 1, 4), (">", 1, 4), ("<", 0, -128)],
)
def test_spc_new_format(tmp_path, order, flags, exponent):
    signal = read(
        write(tmp_path, "a.spc", spc(order, flags, exponent=exponent)), "optical.spc"
    )[0]
    assert signal.x.tolist() == [400, 500, 600] and signal.data.tolist() == [1, 2, 4]
    assert signal.kind == "ftir" and signal.quantity == "Absorbance"


def test_spc_own_x_multiple_and_xyxy(tmp_path):
    signal = read(write(tmp_path, "a.spc", spc(flags=0x80, x=[900, 800, 700])), "optical.spc")[
        0
    ]
    assert signal.x.tolist() == [700, 800, 900] and signal.data.tolist() == [4, 2, 1]
    ys = ((1, 2, 4), (2, 3, 5))
    curves = read(
        write(tmp_path, "m.spc", spc(flags=4, ys=ys, sub_exponents=[4, 6])), "optical.spc"
    )
    assert [c.data.tolist() for c in curves] == [[1, 2, 4], [2, 3, 5]] and curves[
        1
    ].label == "spectrum 2"
    curves = read(write(tmp_path, "x.spc", spc(flags=0xC4, ys=ys, x=[1, 2, 3])), "optical.spc")
    assert curves[1].x.tolist() == [1, 2, 3]
    path = write(tmp_path, "many.spc", spc(flags=4, ys=((1, 2),) * 41))
    refused(path, "optical.spc", "41 spectra")


def test_spc_old_format_swaps_words(tmp_path):
    values = (np.array([1, 2, 4]) * 2.0 ** (32 - 4)).astype(np.int64)
    words = b"".join(struct.pack("<HH", (v >> 16) & 0xFFFF, v & 0xFFFF) for v in values)
    head = bytearray(256)
    struct.pack_into("<BBhfffBB", head, 0, 0, 0x4D, 4, 3.0, 400.0, 600.0, 3, 0)
    signal = read(write(tmp_path, "o.spc", bytes(head) + words), "optical.spc")[0]
    assert signal.data.tolist() == [1, 2, 4] and signal.kind == "uvvis"


@pytest.mark.parametrize(
    ("options", "kind"),
    [
        (dict(xtype=13), "raman"),
        (dict(xtype=1, exper=11), "raman"),
        (dict(xtype=3), "uvvis"),
        (dict(xtype=10), "nmr"),
        (dict(xtype=1, comment=b"raman test"), "ftir"),
        (dict(flags=0x20, xtype=0, labels=b"Magnetic field (G)\0Signal\0"), "epr.cw"),
    ],
)
def test_spc_x_type_decides_the_kind(tmp_path, options, kind):
    signal = read(write(tmp_path, "a.spc", spc(**options)), "optical.spc")[0]
    assert signal.kind == kind
    assert bool(signal.metadata["warnings"]) == ("comment" in options)
    if kind == "epr.cw":
        assert signal.x.tolist() == [40, 50, 60] and signal.quantity == "Signal"


@pytest.mark.parametrize("options", [dict(xtype=9), dict(xtype=0), dict(ytype=1)])
def test_spc_that_is_no_supported_spectrum(tmp_path, options):
    assert matches(write(tmp_path, "a.spc", spc(**options)))["optical.spc"].hint


def test_damaged_spc(tmp_path):
    for flags in (0, 4, 0xC4, 0x81):
        data = spc(flags=flags, ys=((1, 2, 4), (1, 2, 4)), x=[1, 2, 3])
        damaged(tmp_path / "a.spc", "optical.spc", data)
    with pytest.raises(DataFormatError):
        FORMATS["optical.spc"].read(write(tmp_path, "cut.spc", spc()[:-3]))


# ---- OMNIC, OPUS, WDF -------------------------------------------------------


def spa(xunit=1, yunit=17, intensities=1) -> bytes:
    head = bytearray(1024)
    head[:18] = b"Spectral Data File"
    head[30:36] = b"sample"
    struct.pack_into("<H", head, 294, 1 + intensities)
    struct.pack_into("<BBII", head, 304, 2, 0, 600, 140)
    for i in range(intensities):
        struct.pack_into("<BBII", head, 320 + 16 * i, 3, 0, 1024, 12)
    struct.pack_into("<iiiiff", head, 600, 3, 3, xunit, yunit, 4000.0, 400.0)
    return bytes(head) + np.array([1, 2, 3], "<f4").tobytes()


def test_omnic_spectrum(tmp_path):
    signal = read(write(tmp_path, "a.spa", spa(yunit=16)), "optical.spa")[0]
    assert signal.x.tolist() == [400, 2200, 4000] and signal.data.tolist() == [3, 2, 1]
    assert signal.quantity == "Transmittance (%)" and signal.metadata["sample_id"] == "sample"
    damaged(tmp_path / "d.spa", "optical.spa", spa())


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("g.spg", spa()),
        ("g2.spa", spa(intensities=2)),
        ("i.spa", spa(xunit=2)),
        ("s.srs", b"Spectral Exte File\r\n" + bytes(600)),
    ],
)
def test_omnic_groups_series_and_interferograms(tmp_path, name, data):
    assert matches(write(tmp_path, name, data))["optical.spa"].hint


def parameters(**values) -> bytes:
    out = b""
    for name, value in values.items():
        if isinstance(value, str):
            body, kind = value.encode() + b"\0" * (2 - len(value) % 2), 2
        elif isinstance(value, int):
            body, kind = struct.pack("<i", value), 0
        else:
            body, kind = struct.pack("<d", value), 1
        out += name.encode() + b"\0" + struct.pack("<HH", kind, len(body) // 2) + body
    out += b"END\0\0\0\0\0"
    return out + b"\0" * (-len(out) % 4)


def opus(blocks) -> bytes:
    start = 24 + 12 * len(blocks)
    entries, body = b"", b""
    for (kind, subtype, series), content in blocks:
        where = struct.pack("<ii", len(content) // 4, start + len(body))
        entries += bytes([kind, subtype, series, 0]) + where
        body += content
    return (
        b"\x0a\x0a\xfe\xfe"
        + struct.pack("<diii", 920622.0, 24, 40, len(blocks))
        + entries
        + body
    )


def opus_spectrum(kind, subtype, series=0, unit="WN"):
    status = parameters(DPF=1, NPT=3, FXV=4000.0, LXV=400.0, CSF=2.0, DXU=unit)
    return [
        ((kind, subtype, series), np.array([1, 2, 3], "<f4").tobytes()),
        ((kind + 16, subtype, series), status),
    ]


@pytest.mark.parametrize(
    ("blocks", "quantity", "kind"),
    [
        (
            opus_spectrum(7, 4) + opus_spectrum(15, 20) + opus_spectrum(15, 16),
            "Absorbance",
            "ftir",
        ),
        (opus_spectrum(7, 4) + opus_spectrum(15, 20), "Transmittance", "ftir"),
        (opus_spectrum(7, 4), "Intensity (a.u.)", "ftir"),
        (
            [((48, 0, 0), parameters(PLF="RAM"))] + opus_spectrum(15, 40),
            "Intensity (a.u.)",
            "raman",
        ),
    ],
)
def test_opus_prefers_the_result_block(tmp_path, blocks, quantity, kind):
    signal = read(write(tmp_path, "s.0", opus(blocks)), "optical.opus")[0]
    assert (signal.quantity, signal.kind.value) == (quantity, kind)
    assert signal.x.tolist() == [400, 2200, 4000] and signal.data.tolist() == [6, 4, 2]


@pytest.mark.parametrize(
    ("blocks", "word"),
    [
        (opus_spectrum(7, 8, unit="PNT"), "interferogram"),
        (opus_spectrum(11, 4), "no sample"),
        (opus_spectrum(15, 16, series=80), "series"),
    ],
)
def test_opus_without_a_usable_spectrum(tmp_path, blocks, word):
    refused(write(tmp_path, "s.0", opus(blocks)), "optical.opus", word)


def test_damaged_opus(tmp_path):
    damaged(tmp_path / "s.0", "optical.opus", opus(opus_spectrum(15, 16)))


def wdf(spectra=1, unit=1, measurement=1, x=(1200.0, 1000.0, 800.0), collected=None) -> bytes:
    n = len(x)
    head = bytearray(512)
    head[:16] = b"WDF1" + struct.pack("<IQ", 1, 512)
    struct.pack_into("<I", head, 60, n)
    struct.pack_into("<QQ", head, 64, spectra, spectra if collected is None else collected)
    struct.pack_into("<I", head, 132, measurement)
    struct.pack_into("<If", head, 152, 6, 18788.0)

    def block(name, body):
        return name + struct.pack("<IQ", 0, 16 + len(body)) + body

    values = np.arange(spectra * n, dtype="<f4").tobytes()
    xlist = struct.pack("<II", 1, unit) + np.array(x, "<f4").tobytes()
    return (
        bytes(head)
        + block(b"DATA", values)
        + block(b"YLST", struct.pack("<IIf", 4, 16, 1.0))
        + block(b"XLST", xlist)
    )


def test_wdf_single_series_and_interrupted(tmp_path):
    signal = read(write(tmp_path, "a.wdf", wdf()), "optical.wdf")[0]
    assert signal.x.tolist() == [800, 1000, 1200] and signal.data.tolist() == [2, 1, 0]
    assert signal.kind == "raman" and signal.axes[0].name == "raman_shift"
    assert signal.quantity == "Intensity (counts)"
    curves = read(
        write(tmp_path, "s.wdf", wdf(spectra=4, collected=2, measurement=2)), "optical.wdf"
    )
    assert len(curves) == 2 and curves[1].data.tolist() == [5, 4, 3]
    nm = read(write(tmp_path, "n.wdf", wdf(unit=3, x=(500.0, 510.0, 520.0))), "optical.wdf")[0]
    assert nm.axes[0].name == "wavelength_nm" and "wavelength" in nm.metadata["warnings"][0]


def test_wdf_maps_long_series_and_unknown_units(tmp_path):
    for name, data, word in (
        ("m.wdf", wdf(spectra=4, measurement=3), "map"),
        ("l.wdf", wdf(spectra=41, measurement=2), "41 spectra"),
        ("u.wdf", wdf(unit=0), "x unit"),
    ):
        refused(write(tmp_path, name, data), "optical.wdf", word)
    damaged(tmp_path / "d.wdf", "optical.wdf", wdf(spectra=2))


# ---- EPR --------------------------------------------------------------------


def bes3t(folder: Path, values=(1.0, 2.0, 3.0), **changes) -> Path:
    fields = {
        "BSEQ": "BIG",
        "IKKF": "REAL",
        "XTYP": "IDX",
        "YTYP": "NODATA",
        "IRFMT": "D",
        "XPTS": len(values),
        "XMIN": 3400,
        "XWID": 100,
        "XNAM": "'Field'",
        "XUNI": "'G'",
        "MWFQ": "9.8e9",
        **changes,
    }
    write(folder, "s.DSC", "#DESC\t1.2\n" + "".join(f"{k}\t{v}\n" for k, v in fields.items()))
    return write(folder, "s.DTA", np.array(values, ">f8").tobytes())


def test_bes3t_field_sweep_and_companions(tmp_path):
    path = bes3t(tmp_path)
    signal = read(path, "epr.bes3t")[0]
    assert signal.x.tolist() == [340, 345, 350] and signal.data.tolist() == [1, 2, 3]
    assert signal.kind == "epr.cw" and signal.metadata["mw_freq_ghz"] == pytest.approx(9.8)
    assert list(matches(tmp_path / "s.DSC")) == ["epr.bes3t_parameters"]
    write(tmp_path, "s.YGF", bytes(8))
    assert list(matches(tmp_path / "s.YGF")) == ["epr.bes3t_parameters"]


@pytest.mark.parametrize(
    ("changes", "word"),
    [
        (dict(XNAM="'Time'", XUNI="'s'"), "not a magnetic field"),
        (dict(YTYP="IGD", YPTS=2), "2D"),
        (dict(XTYP="IGD"), "uneven"),
    ],
)
def test_bes3t_that_is_not_a_field_sweep(tmp_path, changes, word):
    refused(bes3t(tmp_path, **changes), "epr.bes3t", word)


def test_gamry_dta_is_not_epr_and_a_lone_dta_asks_for_its_dsc(tmp_path):
    assert not matches(write(tmp_path, "g.DTA", "EXPLAIN\nTAG\tCV\n"))
    path = write(tmp_path, "b.DTA", np.array([1.0, 2.0], ">f8").tobytes())
    assert "DSC" in matches(path)["epr.bes3t"].hint
    with pytest.raises(DataFormatError):
        FORMATS["epr.bes3t"].read(path)


def test_damaged_bes3t(tmp_path):
    path = bes3t(tmp_path)
    damaged(tmp_path / "s.DSC", "epr.bes3t", (tmp_path / "s.DSC").read_bytes())
    for data in (b"", bytes(7), bytes(800)):
        bes3t(tmp_path)
        path.write_bytes(data)
        with pytest.raises(DataFormatError):
            FORMATS["epr.bes3t"].read(path)
    for changes in (dict(XPTS=10**12), dict(XPTS="abc"), dict(MWFQ="abc"), dict(IRFMT="Q")):
        with pytest.raises(DataFormatError):
            FORMATS["epr.bes3t"].read(bes3t(tmp_path, **changes))


def winepr(folder: Path, pc=True, points=1024, size=1024, extra="") -> Path:
    lines = ["DOS  Format", f"ANZ {points}", "MF  9.7"] if pc else ["JSS  2"]
    lines += ["GST 3400", "GSI 100", "HCF 3450", "HSW 100", extra]
    write(folder, "w.par", "\r".join(lines))
    return write(folder, "w.spc", np.arange(size).astype("<f4" if pc else ">i4").tobytes())


@pytest.mark.parametrize("pc", [True, False])
def test_winepr_and_esp_byte_orders(tmp_path, pc):
    signal = read(winepr(tmp_path, pc), "epr.winepr")[0]
    assert signal.data[:3].tolist() == [0, 1, 2] and signal.kind == "epr.cw"
    assert (signal.x[0], signal.x[-1]) == (340, 350)
    assert signal.metadata["mw_freq_ghz"] == (9.7 if pc else None)
    assert list(matches(tmp_path / "w.par")) == ["epr.par"]


def test_winepr_size_and_2d(tmp_path):
    refused(winepr(tmp_path, size=1000), "epr.winepr", "disagrees")
    refused(winepr(tmp_path, size=2048), "epr.winepr", "2D")
    refused(winepr(tmp_path, extra="JEX time-sweep"), "epr.winepr", "field sweep")
    damaged(tmp_path / "w.par", "epr.winepr", (tmp_path / "w.par").read_bytes())


def test_spc_conflict_between_galactic_and_winepr(tmp_path):
    assert list(matches(winepr(tmp_path))) == ["epr.winepr"]
    galactic = write(tmp_path, "g.spc", spc())
    assert list(matches(galactic)) == ["optical.spc"]
    write(tmp_path, "g.par", "DOS  Format\nANZ 1024\nHCF 3450\nHSW 100\n")
    assert list(matches(galactic)) == ["optical.spc"]  # size does not fit the .par
    write(tmp_path, "alone.spc", np.arange(1024, dtype="<f4").tobytes())
    assert not matches(tmp_path / "alone.spc")


def magnettech(extra: str = "", field_unit="mT") -> str:
    def encode(values):
        return "".join(base64.b64encode(struct.pack("<d", v)).decode() for v in values)

    def curve(name, ytype, unit, offset, slope, values, mode="Pre"):
        return (
            f'<Curve Name="{name}" YType="{ytype}" YUnit="{unit}" XOffset="{offset}" '
            f'XSlope="{slope}" Mode="{mode}">{encode(values)}</Curve>'
        )

    return (
        '\ufeff<?xml version="1.0" encoding="utf-8"?>\n<ESRXmlFile Version="1"><Data>'
        '<Measurement Name="m" MwFreq="9.48"><DataCurves>'
        + curve("BField", "BField", field_unit, 0, 1, [330, 340, 350])
        + curve("MWAbsorption", "MW_Absorption", "", 0.5, 0.5, [1, 2, 3, 4, 5])
        + extra.replace("DATA", encode([10, 20, 30, 40, 50]))
        + "</DataCurves></Measurement></Data></ESRXmlFile>"
    )


def test_magnettech_absorption_against_interpolated_field(tmp_path):
    path = write(tmp_path, "m.xml", magnettech().encode("utf-8"))
    signal = read(path, "epr.magnettech")[0]
    assert signal.x.tolist() == [335, 340, 345, 350] and signal.data.tolist() == [1, 2, 3, 4]
    assert signal.metadata["mw_freq_ghz"] == 9.48
    summed = '<Curve YType="MW_Absorption" XOffset="0.5" XSlope="0.5" Mode="Final">DATA</Curve>'
    path.write_bytes(magnettech(summed).encode("utf-8"))
    assert FORMATS["epr.magnettech"].read(path)[0].data.tolist() == [10, 20, 30, 40]


def test_damaged_magnettech(tmp_path):
    damaged(tmp_path / "m.xml", "epr.magnettech", magnettech().encode("utf-8"))
    for text in (magnettech(field_unit=""), "<!DOCTYPE x><ESRXmlFile/>", "<ESRXmlFile/>"):
        with pytest.raises(DataFormatError):
            FORMATS["epr.magnettech"].read(write(tmp_path, "m.xml", text.encode("utf-8")))


# ---- Agilent ASP, and UV-vis binaries that are only named -------------------


def test_agilent_asp(tmp_path):
    text = "10\n4000.0\n400.0\n1\n2\n4\n" + "\n".join(f"{0.01 * i}" for i in range(10)) + "\n"
    signal = read(write(tmp_path, "a.asp", text), "optical.asp")[0]
    assert (
        signal.kind == "ftir"
        and signal.axes[0].name == "wavenumber"
        and signal.axes[0].reversed
    )
    assert (
        signal.x[[0, -1]].tolist() == [400, 4000] and signal.data[-1] == 0
    )  # 4000 comes first in the file
    with pytest.raises(DataFormatError, match="points it states"):
        optical.read_asp(write(tmp_path, "short.asp", text[:-10]))


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("a.Raw8", b"AVS84\x01" + bytes(400)),
        ("a.ROH", struct.pack("<4f", 70, 49, 51, 48) + bytes(400)),
        ("a.spc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600)),
    ],
)
def test_uv_binaries_are_named_with_a_hint(tmp_path, name, content):
    found = matches(write(tmp_path, name, content))
    assert list(found) == ["optical.uv_binary"] and "export" in found["optical.uv_binary"].hint
