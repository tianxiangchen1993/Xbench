"""XRD, XPS and NMR readers on small synthetic files made here."""

from __future__ import annotations

import contextlib
import struct
import zipfile
from pathlib import Path

import numpy as np
import pytest

from xbench_core.errors import DataFormatError
from xbench_formats import nmr, xps, xrd
from xbench_formats.base import MAX_LINES, Head

SPECS = {s.id: s for s in xrd.FORMATS + xps.FORMATS + nmr.FORMATS}


def head_of(path: Path) -> Head:
    data = path.read_bytes()
    raw = data[:4096]
    lines, encoding = (), ""
    if b"\0" not in raw:
        encoding = "latin-1"
        lines = tuple(data.decode(encoding).splitlines()[:MAX_LINES])
    names = ()
    if raw.startswith(b"PK"):
        try:
            with zipfile.ZipFile(path) as archive:
                names = tuple(archive.namelist())
        except zipfile.BadZipFile:
            pass
    return Head(path, path.suffix.lower(), raw, len(data), lines, encoding, names)


def matches(path: Path) -> dict:
    head = head_of(path)
    return {s.id: m for s in SPECS.values() if (m := s.detect(head)) is not None}


def write(folder: Path, name: str, content) -> Path:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, dict):
        with zipfile.ZipFile(path, "w") as archive:
            for member, text in content.items():
                archive.writestr(member, text)
    else:
        path.write_bytes(content if isinstance(content, bytes) else content.encode("latin-1"))
    return path


def read(path: Path, expected: str):
    found = matches(path)
    assert list(found) == [expected], found
    assert not found[expected].hint
    return SPECS[expected].read(path)


def fails(path: Path, spec: str):
    with pytest.raises(DataFormatError) as error:
        SPECS[spec].read(path)
    return str(error.value)


# ---- builders -------------------------------------------------------------


def xrdml(
    scan_axis="Gonio",
    data='<intensities unit="counts">1 5 2</intensities>',
    positions=None,
    mtype="Scan",
    scans=1,
    extra="",
):
    positions = positions or (
        '<positions axis="2Theta" unit="deg"><startPosition>10</startPosition>'
        "<endPosition>12</endPosition></positions>"
    )
    scan = (
        f'<scan scanAxis="{scan_axis}"><dataPoints>{positions}{extra}'
        f'<commonCountingTime unit="seconds">2.5</commonCountingTime>{data}</dataPoints></scan>'
    )
    return (
        '<?xml version="1.0"?><xrdMeasurements xmlns="http://www.xrdml.com/XRDMeasurement/9.9">'
        f'<xrdMeasurement measurementType="{mtype}"><usedWavelength><kAlpha1>1.5406</kAlpha1>'
        f"</usedWavelength>{scan * scans}</xrdMeasurement></xrdMeasurements>"
    )


def brml(rows=("1,1,10,5,100", "1,2,11,5.5,200", "1,1,12,6,300"), size=1):
    raw = (
        '<RawData xmlns:xsi="x"><DataRoutes><DataRoute><ScanInformation><MeasurementPoints>3'
        "</MeasurementPoints></ScanInformation>"
        + "".join(f"<Datum>{r}</Datum>" for r in rows)
        + '<DataViews><RawDataView Start="0" Length="1" LogicName="MeasuredTime"/>'
        '<RawDataView Start="1" Length="1" LogicName="AbsorptionFactor"/>'
        '<RawDataView Start="2" Length="2"><Varying><FieldDefinitions FieldName="TwoTheta"/>'
        '<FieldDefinitions FieldName="Theta"/></Varying></RawDataView>'
        '<RawDataView Start="4" Length="1"><Recording LogicName="ScanCounter" Category="Count">'
        f"<Size><X>{size}</X><Y>1</Y></Size></Recording></RawDataView></DataViews></DataRoute>"
        "</DataRoutes><WaveLengthAlpha1 Value='1.5406'/></RawData>"
    )
    return {
        "Experiment0/DataContainer.xml": "<DataContainer/>",
        "Experiment0/RawData0.xml": raw,
    }


def raw1(ranges=1, scan_type=0, steps=4):
    head = bytearray(712)
    head[:7] = b"RAW1.01"
    struct.pack_into("<i", head, 12, ranges)
    struct.pack_into("<d", head, 624, 1.5406)
    block = bytearray(304)
    struct.pack_into("<ii", block, 0, 304, steps)
    struct.pack_into("<d", block, 16, 20.0)
    struct.pack_into("<d", block, 176, 0.5)
    struct.pack_into("<fi", block, 192, 1.0, scan_type)
    struct.pack_into("<ii", block, 252, 4, 0)
    return (
        bytes(head) + (bytes(block) + np.arange(1, steps + 1, dtype="<f4").tobytes()) * ranges
    )


def raw4(name=b"Locked Coupled", record=4, values=(3.0, 7.0, 4.0)):
    head = bytearray(61)
    head[:7] = b"RAW4.00"
    config = bytearray(120)
    struct.pack_into("<II", config, 0, 30, 120)
    struct.pack_into("<d", config, 80, 1.5406)
    block = bytearray(160)
    block[32 : 32 + len(name)] = name
    struct.pack_into("<2d", block, 72, 10.0, 0.1)
    struct.pack_into("<I", block, 88, len(values))
    struct.pack_into("<II", block, 136, record, 0)
    if record == 4:
        data = np.array(values, "<f4").tobytes()
    else:
        data = b"".join(struct.pack("<fi", v, 1) for v in values)
    return bytes(head + config + block) + data


UXD = """; test
_FILEVERSION=2
_WL1=1.5406
_DRIVE='COUPLED'
_STEPSIZE=0.5
_START=3.0
_2THETACOUNTS
3.0 10
3.5 20
_DRIVE='COUPLED'
_STEPSIZE=1
_START=10
_CPS
5 6
7
"""


def ras(axis="TwoTheta", factor=2):
    block = (
        f'*RAS_HEADER_START\n*MEAS_SCAN_AXIS_X_INTERNAL "{axis}"\n*MEAS_SCAN_UNIT_Y "cps"\n'
        f'*HW_XG_WAVE_LENGTH_ALPHA1 "1.540593"\n*RAS_HEADER_END\n*RAS_INT_START\n'
        f"10.0 5.0 1.0\n10.5 6.0 {factor}\n*RAS_INT_END\n"
    )
    return "*RAS_DATA_START\n" + block + "*RAS_DATA_END\n"


def rasx(axis="TwoThetaTheta"):
    conditions = (
        f"<C><ScanInformation><AxisName>{axis}</AxisName><Stop>10.5</Stop><Step>0.5</Step>"
        "<IntensityUnit>counts</IntensityUnit></ScanInformation>"
        "<WavelengthKalpha1>1.540593</WavelengthKalpha1></C>"
    )
    return {
        "Data0/Profile0.txt": "\ufeff10.0\t5\t1\r\n10.5\t6\t3\r\n".encode(),
        "Data0/MesurementConditions0.xml": conditions,
    }


def asc(axis="2theta/theta", count=3):
    return (
        f"*TYPE\t=  Raw\n*CLASS\t=  ASCII CLASS\n"
        f"*SCAN_AXIS\t=  {axis}\n*YUNIT\t=  counts\n*BEGIN\n"
        f"*START\t=  4\n*STOP\t=  5\n*STEP\t=  0.5\n*COUNT\t=  {count}\n1, 2, 3\n*END\n*EOF\n"
    )


def gsas(form="STD"):
    if form == "STD":
        records = "".join(f"{v:8d}" for v in range(100, 110)) + "\n" + f"{' 2   111':>8}" + "\n"
        return f"title\nBANK 1 11 1 CONST 1000.0 2.0 0 0 STD\n{records}"
    if form == "ESD":
        return (
            "title\nBANK 1 2 1 CONS 1000.0 2.0 0 0 ESD\n"
            + "".join(f"{v:8.1f}" for v in (5, 1, 7, 2))
            + "\n"
        )
    return "title\nBANK 1 2 2 CONS 1000.0 2.0 0 0 FXYE\n1000.0 5.0 1.0\n1002.0 7.0 2.0\n"


def vamas(
    mode="NORM",
    scan="REGULAR",
    technique="XPS",
    hv="1486.6",
    blocks=2,
    abscissa="kinetic energy",
    dwell="0.5",
    end="end of experiment",
):
    lines = [
        "VAMAS Surface Chemical Analysis Standard Data Transfer Format 1988 May 4",
        "i",
        "m",
        "o",
        "e",
        "1",
        "comment",
        mode,
        scan,
    ]
    lines += ["1"] + (["1", "0", "0"] if mode == "MAP" else [])
    lines += [
        "0",  # experimental variables
        "-2",
        "12",
        "14",  # analysis source label and energy are only in the first block
        "0",
        "0",
        "0",
        str(blocks),
    ]
    for number in range(blocks):
        lines += [
            f"C 1s/{number + 1}",
            "sample",
            "2020",
            "1",
            "1",
            "0",
            "0",
            "0",
            "0",
            "0",
            technique,
        ]
        lines += ["0", "0"] if mode == "MAP" else []
        lines += ["Al"] if number == 0 else []
        lines += [hv] if number == 0 else []
        lines += ["100", "0", "0"]
        lines += ["0", "0"] if mode == "MAP" else []
        lines += ["0", "0", "FAT", "20", "1", "4.5", "0", "0", "0", "0", "0", "C", "1s", "-1"]
        if scan == "REGULAR":
            lines += [abscissa, "eV", "1200", "1", "2", "counts", "d", "transmission", "d"]
        else:
            lines += ["3", abscissa, "eV", "counts", "d", "transmission", "d"]
        lines += ["pulse counting", dwell, "4", "0", "0", "0", "0", "1", "label", "d", "7"]
        if scan == "REGULAR":
            lines += ["6", "0", "1", "0", "1", "10", "1", "20", "1", "30", "1"]
        else:
            lines += ["9", "0", "1", "0", "1", "0", "1"]
            lines += ["1200", "10", "1", "1201", "20", "1", "1202", "30", "1"]
    return "\r\n".join([*lines, end, ""])


def specs_xy(kinetic="yes", separate=True):
    head = (
        "# Created by:        SpecsLab Prodigy, Version 4\n# XY-Serializer Export Settings:\n"
        f"#   Kinetic Energy Axis:      {kinetic}\n"
        f"#   Count Rate:               Counts per Second\n"
        "#   External Channel Data:    yes\n# Group:   g1\n"
    )

    def region(name, mode, scans):
        text = (
            f"# Region:  {name}\n# Scan Mode:   {mode}\n"
            f"# Values/Curve:  3\n# Excitation Energy: 640\n"
            "# Eff. Workfunction: 4.4\n# Analysis Method:   XPS\n"
        )
        for i, scan in enumerate(scans):
            marker = (
                f"# Cycle: 0, Curve: 0, Scan: {i}" if separate else f"# Cycle: {i}, Curve: 0"
            )
            text += (
                f"{marker}\n# ColumnLabels: energy counts/s\n#\n"
                + "".join(f"{540 + k}  {v}\n" for k, v in enumerate(scan))
                + "\n"
            )
        text += (
            "# External Channel Data Cycle: 0, Curve: 0\n# ColumnLabels: energy counts\n#\n"
            "540 9\n541 9\n542 9\n\n"
        )
        return text

    return (
        head
        + region("Si2p_1", "FixedAnalyzerTransmission", [(1, 2, 3), (3, 4, 5)])
        + region("XAS", "ConstantFinalState", [(1, 1, 1)])
    )


def scienta(axis="Binding Energy [eV]", scale="Binding", size=3):
    two = "Dimension 2 name=Y [mm]\nDimension 2 size=2\nDimension 2 scale=0 1\n"
    return (
        f"[Info]\nNumber of Regions=0001\n\n[Region 1]\nRegion Name=O1s\n"
        f"Dimension 1 name={axis}\n"
        f"Dimension 1 size={size}\n{two}\n[Info 1]\n"
        f"Excitation Energy=600\nEnergy Scale={scale}\n\n"
        "[Data 1]\n 530 1 2\n 531 3 4\n 532 5 6\n"
    )


def casa(blocks=2):
    block = (
        "Cycle 0:s:C1s\n\tCharacteristic Energy eV\t1486.6\tAcquisition Time s\t1\n"
        "Name\t\tC 1s\n"
        "Position\t\t285\nLineshape\t\tGL(30)\nK.E.\tCounts\t\tB.E.\tCPS\tC 1s\n"
        "1200\t10\t\t286.6\t20\t1\n1201\t11\t\t285.6\t22\t1\n"
    )
    return "\n".join([block] * blocks)


def topspin(root: Path, dtype=0, byte_order=0, scale=-1) -> Path:
    procs = (
        f"##TITLE= p\n##$BYTORDP= {byte_order}\n##$DTYPP= {dtype}\n"
        f"##$NC_proc= {scale}\n##$OFFSET= 100\n##$SF= 500\n"
        "##$SI= 4\n##$SW_p= 100000\n##END=\n"
    )
    kind = (">" if byte_order else "<") + ("f8" if dtype == 2 else "i4")
    write(
        root, "7/acqus", "##$NUC1= <29Si>\n##$MASR= 5000\n##$PULPROG= <zg>\n##$SOLVENT= <D2O>\n"
    )
    write(root, "7/pdata/1/procs", procs)
    write(root, "7/pdata/1/title", "my glass\nsecond line\n")
    return write(root, "7/pdata/1/1r", np.array([2, 4, 6, 8], kind).tobytes())


# ---- XRD ------------------------------------------------------------------


def test_xrdml_positions_counts_and_attenuation(tmp_path):
    (curve,) = read(write(tmp_path, "a.xrdml", xrdml()), "xrd.xrdml")
    assert curve.x.tolist() == [10, 11, 12] and curve.data.tolist() == [1, 5, 2]
    assert curve.quantity == "Intensity (counts)" and curve.metadata["wavelength_A"] == 1.5406
    assert curve.metadata["counting_time_s"] == 2.5

    listed = '<positions axis="2Theta"><listPositions>10 10.5 12</listPositions></positions>'
    factors = "<beamAttenuationFactors>1 10 1</beamAttenuationFactors>"
    path = write(
        tmp_path,
        "b.xrdml",
        xrdml(
            data='<counts unit="counts">1 5 2</counts>',
            positions=listed,
            extra=factors,
            scans=2,
        ),
    )
    curves = read(path, "xrd.xrdml")
    assert curves[0].x.tolist() == [10, 10.5, 12] and curves[0].data.tolist() == [1, 50, 2]
    assert "attenuation" in curves[0].metadata["warnings"][0]
    assert [c.metadata["label"] for c in curves] == ["scan 1", "scan 2"]
    done = write(tmp_path, "c.xrdml", xrdml(extra=factors))
    assert read(done, "xrd.xrdml")[0].data.tolist() == [1, 5, 2]


@pytest.mark.parametrize(
    "content",
    [
        xrdml(scan_axis="Omega"),
        xrdml(scan_axis="Phi"),
        xrdml(mtype="Area measurement"),
        xrdml(
            positions='<positions axis="2Theta"><commonPosition>30</commonPosition></positions>'
        ),
        xrdml(scans=41),
        xrdml()[:200],
        xrdml(data="<intensities>1 x 2</intensities>"),
        '<!DOCTYPE a [<!ENTITY b "c">]>' + xrdml(),
    ],
)
def test_xrdml_refusals(tmp_path, content):
    fails(write(tmp_path, "a.xrdml", content), "xrd.xrdml")


def test_brml(tmp_path):
    (curve,) = read(write(tmp_path, "a.brml", brml()), "xrd.brml")
    assert curve.x.tolist() == [10, 11, 12] and curve.data.tolist() == [100, 400, 300]
    assert curve.metadata["wavelength_A"] == 1.5406 and curve.metadata["warnings"]
    fails(write(tmp_path, "b.brml", brml(size=192)), "xrd.brml")
    fails(write(tmp_path, "c.brml", brml(rows=("1,1,10,5,100", "1,1,11"))), "xrd.brml")
    fails(write(tmp_path, "d.brml", brml(rows=("1,1,10,5,100", "1,1,10,6,100"))), "xrd.brml")
    broken = write(tmp_path, "e.brml", brml())
    broken.write_bytes(broken.read_bytes()[:100])
    fails(broken, "xrd.brml")


def test_raw_versions(tmp_path):
    curves = read(write(tmp_path, "a.raw", raw1(ranges=2)), "xrd.raw")
    assert curves[1].x.tolist() == [20, 20.5, 21, 21.5] and curves[1].data.tolist() == [
        1,
        2,
        3,
        4,
    ]
    (curve,) = read(write(tmp_path, "b.raw", raw4()), "xrd.raw")
    assert curve.x == pytest.approx([10, 10.1, 10.2]) and curve.data.tolist() == [3, 7, 4]
    assert curve.metadata["wavelength_A"] == 1.5406
    (curve,) = read(
        write(tmp_path, "c.raw", raw4(record=8, values=(3.0, -1.0, 4.0))), "xrd.raw"
    )
    assert curve.quantity == "Intensity (a.u.)" and curve.metadata["warnings"]
    for name, content in (
        ("rock.raw", raw1(scan_type=3)),
        ("theta.raw", raw4(name=b"Theta")),
        ("short.raw", raw1()[:-2]),
        ("long.raw", raw1() + b"xx"),
        ("s4.raw", raw4()[:-1]),
        ("h4.raw", raw4()[:100]),
        ("many.raw", raw1(ranges=41)),
    ):
        fails(write(tmp_path, name, content), "xrd.raw")


@pytest.mark.parametrize("magic", [b"RAW_1.06Powdat\0\0", b"RAW \0\0\0\0", b"RAW2\0\0\0\0"])
def test_raw_hints(tmp_path, magic):
    assert matches(write(tmp_path, "a.raw", magic + bytes(100)))["xrd.raw"].hint


def test_raw_conflicts(tmp_path):
    assert matches(write(tmp_path, "unknown.raw", b"\x01\x02\x00binary" + bytes(100))) == {}
    assert list(matches(write(tmp_path, "g.raw", gsas()))) == ["xrd.gsas"]
    assert matches(write(tmp_path, "t.raw", "RAW data\n1 2\n")) == {}


def test_uxd(tmp_path):
    first, second = read(write(tmp_path, "a.uxd", UXD), "xrd.uxd")
    assert first.x.tolist() == [3, 3.5] and first.quantity == "Intensity (counts)"
    assert second.x.tolist() == [10, 11, 12] and second.quantity == "Intensity (cps)"
    fails(write(tmp_path, "b.uxd", UXD.replace("'COUPLED'", "'THETA'")), "xrd.uxd")
    fails(write(tmp_path, "c.uxd", UXD.split("3.0 10")[0]), "xrd.uxd")
    fails(write(tmp_path, "d.uxd", UXD.replace("3.5 20", "3.5")), "xrd.uxd")


def test_ras_and_rasx(tmp_path):
    (curve,) = read(write(tmp_path, "a.ras", ras()), "xrd.ras")
    assert curve.data.tolist() == [5, 12] and curve.quantity == "Intensity (cps)"
    fails(write(tmp_path, "b.ras", ras(axis="Omega")), "xrd.ras")
    fails(write(tmp_path, "c.ras", ras()[:-20]), "xrd.ras")
    (curve,) = read(write(tmp_path, "a.rasx", rasx()), "xrd.rasx")
    assert curve.data.tolist() == [5, 18] and curve.metadata["wavelength_A"] == 1.540593
    fails(write(tmp_path, "b.rasx", rasx(axis="Omega")), "xrd.rasx")
    fails(write(tmp_path, "c.rasx", {"Data0/Profile0.txt": "1 2 1\n2 3 1\n"}), "xrd.rasx")


def test_asc(tmp_path):
    (curve,) = read(write(tmp_path, "a.asc", asc()), "xrd.asc")
    assert curve.x.tolist() == [4, 4.5, 5] and curve.data.tolist() == [1, 2, 3]
    fails(write(tmp_path, "b.asc", asc(axis="Omega")), "xrd.asc")
    fails(write(tmp_path, "c.asc", asc(count=4)), "xrd.asc")
    fails(write(tmp_path, "d.asc", asc().split("*END")[0]), "xrd.asc")


@pytest.mark.parametrize(
    ("form", "x", "y", "sigma"),
    [
        ("STD", 11 * [0], [*range(100, 110), 111], None),
        ("ESD", [10, 10.02], [5, 7], [1, 2]),
        ("FXYE", [10, 10.02], [5, 7], [1, 2]),
    ],
)
def test_gsas(tmp_path, form, x, y, sigma):
    (curve,) = read(write(tmp_path, "a.gsas", gsas(form)), "xrd.gsas")
    assert curve.data.tolist() == y
    assert curve.x[0] == 10 and curve.x[1] == pytest.approx(10.02)
    assert (curve.sigma is None) if sigma is None else (curve.sigma.tolist() == sigma)


def test_gsas_time_of_flight_and_truncation(tmp_path):
    tof = gsas().replace("CONST", "SLOG")
    assert matches(write(tmp_path, "a.gsa", tof))["xrd.gsas"].hint
    fails(write(tmp_path, "a.gsa", tof), "xrd.gsas")
    fails(write(tmp_path, "b.gsa", gsas()[:-6]), "xrd.gsas")
    fails(write(tmp_path, "c.gsa", gsas().replace(" 11 1 ", " 99999999 1 ")), "xrd.gsas")


# ---- XPS ------------------------------------------------------------------


@pytest.mark.parametrize("scan", ["REGULAR", "IRREGULAR"])
def test_vamas(tmp_path, scan):
    first, second = read(write(tmp_path, "a.vms", vamas(scan=scan)), "xps.vamas")
    assert (
        second.axes[0].name == "binding_energy"
        and second.metadata["photon_energy_ev"] == 1486.6
    )
    # 1486.6 - KE, and the work function in the block is not subtracted.
    assert second.x[-1] == pytest.approx(286.6)
    assert second.data[-1] == 5.0 and second.quantity == "Intensity (counts/s)"
    assert first.metadata["group"] == "C 1s" and second.metadata["label"] == "C 1s #2"


def test_vamas_variants(tmp_path):
    assert len(read(write(tmp_path, "m.vms", vamas(mode="MAP")), "xps.vamas")) == 2
    auger = read(write(tmp_path, "a.vms", vamas(technique="AES dir")), "xps.vamas")[0]
    assert auger.axes[0].name == "kinetic_energy" and auger.x[0] == 1200
    unknown = read(write(tmp_path, "u.vms", vamas(hv="1e+037", dwell="1e+037")), "xps.vamas")[0]
    assert unknown.axes[0].name == "kinetic_energy" and unknown.quantity == "Intensity (counts)"
    binding = read(write(tmp_path, "b.vms", vamas(abscissa="binding energy")), "xps.vamas")[0]
    assert binding.x[0] == 1200


@pytest.mark.parametrize(
    "content",
    [
        vamas(end=""),
        vamas(blocks=41),
        vamas().replace("\r\n6\r\n", "\r\n600000\r\n"),
        vamas().replace("\r\n2\r\nC 1s/1", "\r\n3\r\nC 1s/1"),
        vamas(technique="SIMS"),
        vamas(scan="MAPPING"),
        vamas()[:300],
        vamas().replace("\r\n20\r\n1\r\n", "\r\n20\r\n"),
    ],
)
def test_vamas_refusals(tmp_path, content):
    fails(write(tmp_path, "a.vms", content), "xps.vamas")


@pytest.mark.parametrize("separate", [True, False])
def test_specs_xy(tmp_path, separate):
    (curve,) = read(write(tmp_path, "a.xy", specs_xy(separate=separate)), "xps.specs_xy")
    assert curve.x.tolist() == [98, 99, 100]  # 640 - KE, ascending
    assert curve.data.tolist() == [4, 3, 2]
    assert curve.metadata["group"] == "Si2p" and "averaged" in curve.metadata["warnings"][0]
    assert any("XAS" in w for w in curve.metadata["warnings"])
    binding = read(write(tmp_path, "b.xy", specs_xy(kinetic="no")), "xps.specs_xy")[0]
    assert binding.x.tolist() == [540, 541, 542]
    fails(write(tmp_path, "c.xy", specs_xy().split("542  5")[0]), "xps.specs_xy")


def test_xy_conflicts(tmp_path):
    assert matches(write(tmp_path, "d.xy", "10 100\n10.1 120\n")) == {}
    assert matches(write(tmp_path, "h.xy", "# 2theta intensity\n10 100\n")) == {}
    assert list(matches(write(tmp_path, "s.xy", specs_xy()))) == ["xps.specs_xy"]


def test_scienta(tmp_path):
    (curve,) = read(write(tmp_path, "a.txt", scienta()), "xps.scienta")
    assert curve.data.tolist() == [3, 7, 11] and "summed" in curve.metadata["warnings"][0]
    kinetic = read(
        write(tmp_path, "b.txt", scienta("Kinetic Energy [eV]", "Kinetic")), "xps.scienta"
    )[0]
    assert kinetic.x.tolist() == [68, 69, 70]
    fails(write(tmp_path, "c.txt", scienta(size=4)), "xps.scienta")
    fails(write(tmp_path, "d.txt", scienta("Photon Energy [eV]")), "xps.scienta")


def test_casa(tmp_path):
    curves = read(write(tmp_path, "a.txt", casa()), "xps.casa")
    assert (
        len(curves) == 2
        and curves[0].x.tolist() == [285.6, 286.6]
        and curves[0].data.tolist() == [22, 20]
    )
    assert any("fitted" in w for w in curves[0].metadata["warnings"])
    fails(write(tmp_path, "b.txt", casa(1).rsplit("\t\t285.6", 1)[0]), "xps.casa")
    fails(write(tmp_path, "c.txt", casa().replace("286.6", "x", 1)), "xps.casa")


@pytest.mark.parametrize(
    ("name", "content", "spec"),
    [
        ("a.sle", b"SQLite format 3\0" + bytes(200), "xps.sle"),
        (
            "a.xml",
            "<?xml version='1.0'?>\n<!-- CORBA XML document created by XMLSerializer2 -->",
            "xps.specs_xml",
        ),
        ("a.spe", b"SOFH\r\nPlatform: PC\r\n", "xps.phi"),
        ("a.ibw", b"\x05\x00" + bytes(60) + b"Kinetic Energy [eV]", "xps.ibw"),
    ],
)
def test_xps_hints(tmp_path, name, content, spec):
    found = matches(write(tmp_path, name, content))
    assert list(found) == [spec] and found[spec].hint


def test_ibw_without_energy_is_left_alone(tmp_path):
    assert matches(write(tmp_path, "a.ibw", b"\x05\x00" + bytes(100))) == {}


# ---- NMR ------------------------------------------------------------------


@pytest.mark.parametrize(("dtype", "order"), [(0, 0), (0, 1), (2, 0)])
def test_topspin_1r(tmp_path, dtype, order):
    (curve,) = read(topspin(tmp_path, dtype, order), "nmr.topspin1d")
    assert curve.x.tolist() == [-50, 0, 50, 100] and curve.data.tolist() == [4, 3, 2, 1]
    assert curve.axes[0].reversed and curve.metadata["label"] == "my glass"
    assert curve.metadata["group"] == "29Si" and curve.metadata["mas_rate_hz"] == 5000


def test_topspin_refusals_and_companions(tmp_path):
    path = topspin(tmp_path)
    for name in ("procs", "title"):
        assert list(matches(path.with_name(name))) == ["nmr.companion"]
    assert list(matches(tmp_path / "7/acqus")) == ["nmr.companion"]
    assert list(matches(write(tmp_path, "7/pdata/1/1i", b"\0" * 16))) == ["nmr.companion"]
    assert list(matches(write(tmp_path, "7/fid", b"\0" * 16))) == ["nmr.companion"]
    assert matches(write(tmp_path, "elsewhere/title", "a title\n")) == {}
    path.write_bytes(path.read_bytes()[:-3])
    fails(path, "nmr.topspin1d")
    path.with_name("procs").write_text("##$SI= many\n")
    fails(path, "nmr.topspin1d")


def test_nmr_hints(tmp_path):
    write(tmp_path, "3/acqus", "##$NUC1= <1H>\n")
    assert matches(write(tmp_path, "3/ser", b"\0" * 16))["nmr.topspin_raw"].hint
    write(tmp_path, "4/pdata/1/procs", "##$SI= 4\n")
    assert matches(write(tmp_path, "4/pdata/1/2rr", b"\0" * 16)).keys() == {"nmr.topspin2d"}
    for magic in (b"JEOL.NMR", b"RMN.LOEJ"):
        assert matches(write(tmp_path, "a.jdf", magic + bytes(100)))["nmr.jeol"].hint


# ---- damaged files ---------------------------------------------------------

DAMAGE = [
    ("a.xrdml", xrdml(), "xrd.xrdml"),
    ("a.brml", brml(), "xrd.brml"),
    ("a.raw", raw1(), "xrd.raw"),
    ("b.raw", raw4(), "xrd.raw"),
    ("a.uxd", UXD, "xrd.uxd"),
    ("a.ras", ras(), "xrd.ras"),
    ("a.rasx", rasx(), "xrd.rasx"),
    ("a.asc", asc(), "xrd.asc"),
    ("a.gsa", gsas(), "xrd.gsas"),
    ("a.vms", vamas(), "xps.vamas"),
    ("a.xy", specs_xy(), "xps.specs_xy"),
    ("a.txt", scienta(), "xps.scienta"),
    ("b.txt", casa(), "xps.casa"),
]


@pytest.mark.parametrize(("name", "content", "spec"), DAMAGE, ids=[d[2] + d[0] for d in DAMAGE])
def test_damage_never_escapes(tmp_path, name, content, spec):
    """Cut and scrambled files give curves or a DataFormatError, never anything else."""
    path = write(tmp_path, name, content)
    good = path.read_bytes()
    rng = np.random.default_rng(1)
    variants = [good[:n] for n in range(0, len(good), max(1, len(good) // 80))]
    for _ in range(150):
        bad = bytearray(good)
        for at in rng.integers(0, len(bad), rng.integers(1, 5)):
            bad[at] = rng.choice([0, 255, ord("9"), ord("-"), ord("\n"), ord(" ")])
        variants.append(bytes(bad))
    head = head_of(path)
    for data in variants:
        path.write_bytes(data)
        SPECS[spec].detect(head)
        SPECS[spec].detect(head_of(path))
        with contextlib.suppress(DataFormatError):
            SPECS[spec].read(path)
    path.write_bytes(b"")
    fails(path, spec)
    path.unlink()
    fails(path, spec)
