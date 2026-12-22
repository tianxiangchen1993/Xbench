"""Write a small synthetic raw-data folder (with typical faults) to try the workflow on."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np


def write(path: Path, *columns, header: str = "", encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = "\n".join(" ".join(f"{v:.6g}" for v in row) for row in zip(*columns))
    path.write_text(f"{header}{rows}\n", encoding=encoding)


def _text(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _spectra(root: Path, peak, rng) -> None:
    """One small file for each spectroscopy, with bands at known positions."""
    nm = np.arange(300, 801, 1.0)
    absorbance = 0.05 + peak(nm, 420, 40, 0.8) + peak(nm, 610, 60, 0.4)
    _text(root / "uvvis" / "Dye.txt", ['"Dye - RawData"', '"Wavelength nm."\t"Abs."',
                                       *(f"{a:.2f}\t{b:.5f}" for a, b in zip(nm, absorbance))])

    energy = np.arange(1190, 1215.001, 0.1)                        # kinetic energy with Al K alpha
    binding = 1486.6 - energy
    counts = np.round(200 + peak(binding, 284.8, 1.2, 5000) + peak(binding, 288.5, 1.4, 1200))
    header = ["VAMAS Surface Chemical Analysis Standard Data Transfer Format 1988 May 4", "XBench", "demo", "demo",
              "synthetic", "0", "NORM", "REGULAR", "1", "0", "0", "0", "0", "0", "1"]
    block = ["C 1s", "Sample", "2026", "1", "1", "12", "0", "0", "0", "0", "XPS", "Al", "1486.6", "300", "1E37",
             "1E37", "1E37", "1E37", "FAT", "20", "1", "0", "1E37", "1E37", "1E37", "1E37", "1E37", "C", "1s",
             "-1", "kinetic energy", "eV", f"{energy[0]:.1f}", "0.1", "1", "counts", "d", "pulse counting", "0.1",
             "1", "0", "1E37", "1E37", "1E37", "0", str(counts.size), f"{counts.min():.0f}", f"{counts.max():.0f}",
             *(f"{c:.0f}" for c in counts), "end of experiment"]
    _text(root / "xps" / "C1s.vms", header + block)

    wavenumber = np.arange(400, 4001, 2)
    transmittance = 95 - peak(wavenumber, 1650, 40, 60) - peak(wavenumber, 2920, 60, 35)
    values = np.round(transmittance * 100).astype(int)
    rows = [" ".join([str(wavenumber[i]), *map(str, values[i:i + 8])]) for i in range(0, values.size, 8)]
    _text(root / "ftir" / "Film.jdx", [
        "##TITLE=Film", "##JCAMP-DX=4.24", "##DATA TYPE=INFRARED SPECTRUM", "##XUNITS=1/CM",
        "##YUNITS=TRANSMITTANCE", "##XFACTOR=1", "##YFACTOR=0.0001", "##FIRSTX=400", "##LASTX=4000",
        f"##NPOINTS={values.size}", f"##FIRSTY={values[0] * 0.0001:.4f}", "##XYDATA=(X++(Y..Y))", *rows, "##END="])

    shift = np.arange(100, 1800, 1.5)
    raman = rng.poisson(40 + peak(shift, 520.7, 8, 2000) + peak(shift, 1350, 40, 400)).astype(float)
    _text(root / "raman" / "Silicon.txt", [
        "#Acq. time (s)=\t10", "#Accumulations=\t2", "#Laser=\t532", "#AxisType[0]=Intens",
        "#AxisUnit[0]=Cnt", "#AxisType[1]=Spectr", "#AxisUnit[1]=1/cm",
        *(f"{a:.3f}\t{b:.0f}" for a, b in zip(shift, raman))])

    ppm = np.linspace(200, 0, 4096)
    nmr = peak(ppm, 128.0, 1.5, 1000) + peak(ppm, 30.0, 2.0, 600)
    _text(root / "nmr" / "Carbon.txt", [
        "# LEFT = 200.0 ppm. RIGHT = 0.0 ppm.", "#", f"# SIZE = {ppm.size} ( = number of points)", "#",
        *(f"{v:.3f}" for v in nmr)])

    field = np.arange(330, 350.001, 0.02)
    derivative = -(field - 340.0) / 0.4 * np.exp(-0.5 * ((field - 340.0) / 0.4) ** 2)
    _text(root / "epr" / "Radical.txt", ["Magnetic field (mT)\tIntensity",
                                         *(f"{a:.3f}\t{b:.6f}" for a, b in zip(field, derivative))])


def make(root: Path) -> Path:
    if root.exists():
        raise SystemExit(f"{root} already exists; delete it or give another folder name")
    rng = np.random.default_rng(7)
    peak = lambda x, c, w, h: h * np.exp(-4 * np.log(2) * ((x - c) / w) ** 2)  # noqa: E731
    tt = np.arange(10, 80, 0.05)
    for name, shift in (("SampleA", 0.0), ("SampleB", 0.25)):
        y = 60 + sum(peak(tt, c + shift, 0.35, h) for c, h in ((28.4, 900), (47.3, 520), (56.1, 300), (69.1, 120)))
        y = rng.poisson(y).astype(float)
        if name == "SampleB":
            y[300] = 2500                                   # detector glitch
            y[700] = np.nan                                 # dead point
        write(root / "xrd" / f"{name}.xye", tt, y, np.sqrt(np.nan_to_num(y, nan=1)), header="# 2θ intensity error\n",
              encoding="gbk")
    calc = 60 + sum(peak(tt, c, 0.35, h) for c, h in ((28.4, 900), (47.3, 520), (56.1, 300), (69.1, 120)))
    obs = rng.poisson(calc).astype(float)
    write(root / "xrd" / "SampleA_refined.xye", tt, obs, calc, obs - calc, header="# x Yobs Ycalc Ydiff\n")
    q = np.arange(0.6, 25, 0.02)
    r = np.arange(0.5, 30, 0.02)
    for i, name in enumerate(("SampleA", "SampleB")):
        s = 1 + np.exp(-0.012 * q**2) * np.sin((2.4 + 0.05 * i) * q) * 1.4
        g = sum(np.sin(0) + peak(r, c * (1 + 0.01 * i), 0.3, h) for c, h in ((2.4, 6), (3.9, 4), (4.6, 5), (6.1, 3)))
        g = g + np.exp(-r / 9) * np.sin(2.6 * r) - 0.4
        write(root / "pdf" / f"{name}-qmax25.sq", q, s)
        write(root / "pdf" / f"{name}-qmax25.fq", q, q * (s - 1))
        write(root / "pdf" / f"{name}-qmax25.gr", r, g)
        model = g + 0.15 * np.sin(5 * r) * np.exp(-r / 12)
        write(root / "pdf" / "fits" / f"{name}_curve.fgr", r, model, g, g - model)
    e = np.r_[np.arange(8900, 9100, 0.5), np.arange(9100, 9400, 2)]
    for i, name in enumerate(("Foil", "Oxide")):
        mu = 0.5 + np.arctan((e - 8979 - 3.5 * i) / 1.5) / np.pi + peak(e, 8986 + 9 * i, 9, 0.15 + 0.4 * i)
        write(root / "xas" / f"{name}.nor", e[::-1] if i else e, mu[::-1] if i else mu, header="# energy norm\n")
    v = np.r_[np.linspace(0, 1, 200), np.linspace(1, 0, 200)]
    path = root / "echem" / "SampleA" / "cv.txt"
    path.parent.mkdir(parents=True)
    current = 1e-3 * (peak(v, 0.62, 0.15, 1.2) * (np.arange(400) < 200) - peak(v, 0.5, 0.15, 1.0) * (np.arange(400) >= 200))
    path.write_text("Synthetic\nCyclic Voltammetry\nInstrument Model: CHI760E\nSegment = 2\nPotential/V, Current/A\n"
                    + "\n".join(f"{a:.4f}, {b:.6e}" for a, b in zip(v, current)), encoding="utf-8")
    _spectra(root, peak, rng)
    (root / "xrd" / "decimal_comma.xye").write_text("\n".join(f"{a},5 {b},1 1,0" for a, b in zip(range(9), range(9))))
    return root


if __name__ == "__main__":
    print("Wrote", make(Path(sys.argv[1] if len(sys.argv) > 1 else "demo_data").resolve()))
