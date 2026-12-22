"""Steps 1-3 of the workflow: read raw files, clean them, analyse them.

No Origin and no Windows needed. Raw files are only ever read; everything the
cleaning changes is written to the log that ends up in cleaning_log.csv.
"""
from __future__ import annotations

import fnmatch
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT / "src", ROOT / "Origin-draw"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from origin_plot_plan import nice_range  # noqa: E402
from origin_plot_style import CALC_COLOR, DIFF_COLOR, OBS_COLOR, SAMPLE_COLORS_B  # noqa: E402
from xbench_core.discovery import DEFAULT_EXCLUDES  # noqa: E402
from xbench_core.errors import XBenchError  # noqa: E402
from xbench_core.kinds import DataKind, kind_for_path, sniff_kind, spec_for  # noqa: E402
from xbench_core.naming import extract_qmax  # noqa: E402
from xbench_core.plugins import load_plugins  # noqa: E402
from xbench_core.readers import read_table  # noqa: E402
from xbench_core.signals import Signal, load_signal  # noqa: E402
from xbench_core.units import AXIS_LABELS  # noqa: E402
from xbench_formats.detect import OVERRIDES, Identification, identify, load  # noqa: E402

DEFAULTS: dict[str, Any] = {
    "wavelength_A": None,       # X-ray wavelength; adds d spacing to diffraction peaks
    "crop": {},                 # {"xye": [10, 90]}: keep only this x range, per data type
    "normalize": {},            # {"xye": "max"}: "max" or "minmax", per data type
    "spikes": "flag",           # "flag" (report only), "remove" or "ignore"
    "duplicates": "average",    # repeated x values: "average" or "keep"
    "max_curves_per_graph": 6,
    "max_peaks": 8,
    "labels": {},               # {"file name without extension": "legend text"}
    "file_types": {},           # {"raman/*.txt": "raman"}: what a plain table is, or "ignore"
}
CHOICES = {"spikes": ("flag", "remove", "ignore"), "duplicates": ("average", "keep")}
TABLE_SUFFIXES = {".csv", ".txt", ".dat"}
ECHEM = "Electrochemistry"
SECTIONS = {"xy": "Diffraction", "xye": "Diffraction", "uvvis": "UV-vis", "xps": "XPS", "ftir": "FTIR",
            "raman": "Raman", "nmr": "Solid-state NMR", "epr.cw": "EPR"}
NEW_SECTIONS = ("UV-vis", "XPS", "FTIR", "Raman", "Solid-state NMR", "EPR")
# a plain table is drawn without being asked only with one of these extensions
PLAIN_SUFFIXES = TABLE_SUFFIXES | {"", ".asc", ".dpt", ".tsv", ".prn", ".xy"}
# files of these types that are not recognised are listed, so that nothing measured goes missing
LISTED_SUFFIXES = TABLE_SUFFIXES | {".asc", ".dpt", ".tsv", ".prn"}
# not measurements: left out without a line in the log
QUIET_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".svg", ".pdf", ".doc", ".docx",
                  ".ppt", ".pptx", ".xls", ".xlsx", ".opj", ".opju", ".py", ".md", ".json", ".yaml", ".yml",
                  ".toml", ".ini", ".cfg", ".log", ".html", ".htm", ".cif", ".inp", ".out", ".bat", ".cmd",
                  ".ps1", ".sh", ".lnk", ".db", ".bak", ".tmp", ".info"}
Range = tuple[float, float, float]


@dataclass
class Curve:
    path: Path
    source: str
    kind: str
    section: str
    label: str
    x: np.ndarray
    y: np.ndarray
    x_title: str
    y_title: str
    sigma: np.ndarray | None = None
    calc: np.ndarray | None = None
    given_diff: np.ndarray | None = None
    qmax: float | None = None
    group: str = ""                 # curves of different groups never share a graph
    x_reversed: bool = False
    recognised: str = ""
    because: str = ""
    meta: dict[str, Any] = field(default_factory=dict)
    changes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metrics: list[tuple[str, float | str, str]] = field(default_factory=list)

    @property
    def is_fit(self) -> bool:
        return self.calc is not None

    @property
    def residual(self) -> np.ndarray:
        assert self.calc is not None
        return self.y - self.calc


@dataclass
class Series:
    curve: int
    role: str        # "line", "obs", "calc" or "diff"
    color: str
    label: str


@dataclass
class Figure:
    """One Origin graph. The names match what Origin-draw's helpers expect."""
    graph_id: str
    origin_name: str
    title: str
    section: str
    curves: list[Curve]
    series: list[Series]
    x_title: str
    y_title: str
    x_range: Range = (0.0, 1.0, 0.2)       # always ascending; x_reversed says how to draw it
    y_range: Range = (0.0, 1.0, 0.2)
    x_reversed: bool = False

    def arrays(self, item: Series) -> tuple[np.ndarray, np.ndarray]:
        curve = self.curves[item.curve]
        if item.role == "calc":
            return curve.x, curve.calc
        if item.role == "diff":
            return curve.x, shifted_residual(curve)
        return curve.x, curve.y


@dataclass
class Panel:
    graph_id: str
    origin_name: str
    title: str
    section: str
    parts: tuple[Figure, ...]
    rows: int
    cols: int


def shifted_residual(curve: Curve) -> np.ndarray:
    """obs - calc moved below the data. Only a constant is added, so any misfit stays visible."""
    low = min(curve.y.min(), curve.calc.min())
    span = max(curve.y.max() - low, 1e-12)
    return curve.residual + (low - 0.08 * span - curve.residual.max())


def load_config(path: Path | None) -> dict[str, Any]:
    import json
    config = dict(DEFAULTS)
    if path is not None:
        given = json.loads(path.read_text(encoding="utf-8-sig"))
        unknown = set(given) - set(DEFAULTS)
        if unknown:
            raise ValueError(f"Unknown setting in {path.name}: {', '.join(sorted(unknown))}")
        config.update(given)
    for key, allowed in CHOICES.items():
        if config[key] not in allowed:
            raise ValueError(f"{key} must be one of {', '.join(allowed)}")
    for kind, method in config["normalize"].items():
        if method not in ("max", "minmax"):
            raise ValueError(f"normalize.{kind} must be max or minmax")
    types = config["file_types"]
    if not isinstance(types, dict) or any(value not in OVERRIDES for value in types.values()):
        raise ValueError(f"file_types must map a file pattern to one of {', '.join(OVERRIDES)}")
    return config


# ---- 1. read ---------------------------------------------------------------

def find_files(root: Path, exclude: Path | None = None) -> list[Path]:
    result = []
    for path in sorted(root.rglob("*"), key=lambda p: str(p).casefold()):
        if not path.is_file() or path.name.startswith((".", "~$")):
            continue
        if any(part in DEFAULT_EXCLUDES or part.endswith("_XBench") for part in path.relative_to(root).parts[:-1]):
            continue
        if exclude is not None and exclude in path.parents:
            continue
        result.append(path)
    return result


def _kind(path: Path) -> DataKind | None:
    return kind_for_path(path) or sniff_kind(path)


def _label(path: Path, config: dict[str, Any]) -> str:
    name = re.sub(r"\.lorch$", "", path.stem, flags=re.I)
    return config["labels"].get(path.stem, config["labels"].get(name, name))


def _nmr_label(path: Path, signal: Signal, config: dict[str, Any]) -> str:
    """Every TopSpin spectrum is called 1r: use the title typed in TopSpin, and the experiment number."""
    folder = path.parents[2] if len(path.parents) > 2 and path.parents[1].name.lower() == "pdata" else path.parent
    title = " ".join((signal.label or "").split())
    if len(title) > 40:
        title = title[:37].rstrip() + "..."
    name = title if title in ("", folder.name) else f"{title} ({folder.name})"
    return config["labels"].get(folder.name, name or folder.name)


def _override(source: str, config: dict[str, Any]) -> str | None:
    return next((value for pattern, value in config["file_types"].items() if fnmatch.fnmatch(source, pattern)),
                None)


def _identify(path: Path, root: Path, config: dict[str, Any]) -> Identification:
    source = path.relative_to(root)
    return identify(path, override=_override(source.as_posix(), config), relative=Path(root.name) / source)


def read_curve(path: Path, root: Path, config: dict[str, Any]) -> Curve:
    """The first curve of a file; use read_curves for files that hold several."""
    return read_curves(path, root, config)[0]


def read_curves(path: Path, root: Path, config: dict[str, Any],
                found: Identification | None = None) -> list[Curve]:
    found = found or _identify(path, root, config)
    if found.status in ("ambiguous", "unreadable", "companion"):
        raise ValueError(found.hint or found.reason)
    known = found.format is not None and not found.format.id.startswith("suffix.") and found.kind != "table"
    if not known:       # the extensions and plain tables of before are read the way they were
        try:
            curve = _read_old(path, root, config, _kind(path) if found.kind != "table" else None)
            curves = [curve]
        except XBenchError:
            if found.format is None or found.kind != "table":
                raise
            curves = _read_signals(path, root, config, found)
    else:
        curves = _read_signals(path, root, config, found)
    for curve in curves:
        curve.recognised = found.format.label if found.format else ""
        curve.because = found.reason
        curve.warnings += [w for w in found.warnings if w not in curve.warnings]
    return curves


def _read_signals(path: Path, root: Path, config: dict[str, Any], found: Identification) -> list[Curve]:
    signals = load(path, found)
    if len(signals) == 0:
        raise ValueError("the file holds no spectrum")
    return [_curve(signal, path, root, config, found, i if len(signals) > 1 else None)
            for i, signal in enumerate(signals, 1)]


def _curve(signal: Signal, path: Path, root: Path, config: dict[str, Any], found: Identification,
           number: int | None) -> Curve:
    kind = str(signal.kind or found.kind or "table")
    label = _nmr_label(path, signal, config) if path.name.lower() == "1r" else _label(path, config)
    if number is not None:
        label = f"{label} {signal.label or number}"
    axis = signal.axes[0]
    symbol = AXIS_LABELS.get(axis.name, (axis.name, axis.unit))[0]
    x_title = f"{symbol} ({axis.unit})" if axis.unit else symbol
    curve = Curve(path, path.relative_to(root).as_posix(), kind, SECTIONS.get(kind, "Other data"), label,
                  np.array(signal.x), np.array(signal.data), x_title, signal.quantity or "y",
                  sigma=None if signal.sigma is None else np.array(signal.sigma), qmax=extract_qmax(path.stem),
                  group=str(signal.metadata.get("group", "")), x_reversed=axis.reversed,
                  meta=dict(signal.metadata))
    curve.warnings += list(signal.metadata.get("warnings", ()))
    percent = curve.y_title in ("Transmittance (%)", "Reflectance (%)")
    if percent and curve.y.size and np.nanmedian(curve.y) > 200:
        curve.warnings.append(f"the file calls these values {curve.y_title}, but most are far above 100: "
                              "they may be detector counts")
    return curve


def _read_old(path: Path, root: Path, config: dict[str, Any], kind: DataKind | None) -> Curve:
    source = path.relative_to(root).as_posix()
    label = _label(path, config)
    if kind is None:
        table = read_table(path)
        if table.n_rows < 5:
            raise ValueError("fewer than 5 rows of numbers")
        x, y = table.xy()
        curve = Curve(path, source, "table", "Other data", label, x.copy(), y.copy(),
                      table.columns[0] if table.named_columns else "x",
                      table.columns[1] if table.named_columns else "y")
        if table.n_columns > 2:
            curve.warnings.append(f"{table.n_columns} columns, only the first two are plotted")
        curve.warnings += table.warnings
        return curve
    spec = spec_for(kind)
    if kind.value in ("hkl", "wavelet", "lcf"):
        raise ValueError(f"{kind.value} files need the project's TOPAS or XAS tool")
    if spec.technique.value == ECHEM:
        from xbench_echem.io import load_chi_signal
        signal = load_chi_signal(path)
    else:
        signal = load_signal(path)
    extra = list(signal.original_metadata.get("extra_columns", {}).values())
    symbol, unit = AXIS_LABELS.get(spec.x_axis, (spec.x_axis, ""))
    curve = Curve(path, source, kind.value, "Diffraction" if spec.technique.value in ("XRD", "ND")
                  else {"TotalScattering": "Total scattering"}.get(spec.technique.value, spec.technique.value),
                  label, np.array(signal.x), np.array(signal.data),
                  f"{symbol} ({unit})" if unit else symbol, spec.y_label, x_reversed=spec.x_reversed,
                  sigma=None if signal.sigma is None else np.array(signal.sigma), qmax=extract_qmax(path.stem))
    if kind.value == "fgr":        # r, Gcalc, Gobs, Gdiff
        curve.calc, curve.y, curve.given_diff = curve.y, np.array(extra[0]), np.array(extra[1])
    elif kind.value in ("xye", "xy") and len(extra) >= 2:   # x, Yobs, Ycalc, Ydiff
        curve.calc, curve.given_diff = np.array(extra[0]), np.array(extra[1])
    curve.warnings += list(signal.original_metadata.get("reader_warnings", ()))
    curve.warnings += [f for f in signal.metadata.get("qc_flags", ()) if f != "BIN_PAIR_MISSING"]
    if spec.technique.value == ECHEM and curve.y_title == "Current (A)":
        curve.y, curve.y_title = curve.y * 1000.0, "Current (mA)"
        curve.changes.append("current converted from A to mA")
    if spec.technique.value == ECHEM and "/" in source and path.stem not in config["labels"]:
        curve.label = f"{path.parent.name} {path.stem}"      # the folder is the sample, as in the CHI tool
    return curve


# ---- 2. clean --------------------------------------------------------------

def _columns(curve: Curve) -> list[str]:
    return [n for n in ("x", "y", "sigma", "calc", "given_diff") if getattr(curve, n) is not None]


def _keep(curve: Curve, index: np.ndarray) -> None:
    for name in _columns(curve):
        setattr(curve, name, getattr(curve, name)[index])


def spike_mask(y: np.ndarray, sigma: np.ndarray | None = None) -> np.ndarray:
    """Single points far from two neighbours that agree with each other (detector glitches).

    A real peak has more than one point on it, so its neighbours are raised as well.
    """
    mask = np.zeros(y.size, bool)
    if y.size < 9:
        return mask
    middle = (y[:-2] + y[2:]) / 2
    jump = np.abs(y[1:-1] - middle)
    gap = np.abs(y[2:] - y[:-2])
    noise = max(1.4826 * float(np.median(np.abs(jump - np.median(jump)))), 1e-12 * float(np.ptp(y)))
    hit = (jump > 12 * noise) & (jump > 5 * gap) & (jump > 0.02 * np.ptp(y))
    step = np.abs(np.diff(y))
    left, right = np.zeros_like(jump), np.zeros_like(jump)
    left[1:], right[:-1] = step[:-2], step[2:]       # are the neighbours themselves part of a peak?
    hit &= np.maximum(left, right) < 0.2 * jump
    if sigma is not None:
        hit &= jump > 8 * sigma[1:-1]
    mask[1:-1] = hit
    return mask


def clean(curve: Curve, config: dict[str, Any]) -> Curve:
    log = curve.changes
    before = curve.x.size
    finite = np.all([np.isfinite(getattr(curve, n)) for n in _columns(curve)], axis=0)
    if not finite.all():
        _keep(curve, finite)
        log.append(f"removed {before - int(finite.sum())} rows with NaN or infinite values")
        curve.warnings = [w for w in curve.warnings if "NaN" not in w and w != "NONFINITE"]
    # A voltammogram sweeps back and forth: its row order is part of the measurement.
    if curve.section == "EPR":
        # Averaging repeated field values would remove measured points; only turn a falling sweep around.
        if np.all(np.diff(curve.x) <= 0) and curve.x[0] > curve.x[-1]:
            _keep(curve, np.arange(curve.x.size)[::-1])
            log.append("sorted by x")
    elif curve.section != ECHEM:
        if np.any(np.diff(curve.x) < 0):
            _keep(curve, np.argsort(curve.x, kind="stable"))
            log.append("sorted by x")
        values, inverse, counts = np.unique(curve.x, return_inverse=True, return_counts=True)
        repeated = curve.x.size - values.size
        if repeated and config["duplicates"] == "average":
            for name in _columns(curve):
                data = getattr(curve, name)
                if name == "sigma":
                    setattr(curve, name, np.sqrt(np.bincount(inverse, data**2)) / counts)
                else:
                    setattr(curve, name, np.bincount(inverse, data) / counts)
            curve.x = values
            log.append(f"averaged {repeated} repeated x values")
        elif repeated:
            curve.warnings.append(f"{repeated} repeated x values kept")
    limits = config["crop"].get(curve.kind)
    if limits:
        inside = (curve.x >= limits[0]) & (curve.x <= limits[1])
        if not inside.all():
            log.append(f"cropped to {limits[0]:g} - {limits[1]:g}, removed {int((~inside).sum())} rows")
            _keep(curve, inside)
    # An NMR line can be a single point, so it is never treated as a detector glitch.
    if config["spikes"] != "ignore" and curve.x.size and curve.section not in (ECHEM, "Solid-state NMR"):
        spikes = spike_mask(curve.y, curve.sigma)
        if spikes.any():
            where = ", ".join(f"{v:g}" for v in curve.x[spikes][:5]) + (" ..." if spikes.sum() > 5 else "")
            if config["spikes"] == "remove":
                _keep(curve, ~spikes)
                log.append(f"removed {int(spikes.sum())} single-point spikes at x = {where}")
            else:
                curve.warnings.append(f"{int(spikes.sum())} possible single-point spikes at x = {where} (kept)")
    if curve.x.size < 2:
        raise ValueError("fewer than 2 rows left after cleaning")
    method = config["normalize"].get(curve.kind)
    if method:
        low = curve.y.min() if method == "minmax" else 0.0
        scale = curve.y.max() - low
        if not scale > 0:
            raise ValueError("cannot normalise: the maximum is not positive")
        for name in _columns(curve):
            if name in ("y", "calc"):
                setattr(curve, name, (getattr(curve, name) - low) / scale)
            elif name in ("sigma", "given_diff"):
                setattr(curve, name, getattr(curve, name) / scale)
        curve.y_title = "Normalised " + curve.y_title.replace("(a.u.)", "").strip().lower()
        log.append(f"normalised ({method}), divided by {scale:g}")
    return curve


# ---- 3. analyse ------------------------------------------------------------

def find_peaks(x: np.ndarray, y: np.ndarray, limit: int, min_height: float = 0.05):
    """(position, height above local background, FWHM), highest first. An estimate, not a profile fit."""
    span = float(np.ptp(y))
    found = []
    inner = np.flatnonzero((y[1:-1] > y[:-2]) & (y[1:-1] >= y[2:])) + 1
    for i in inner:
        left_higher = np.flatnonzero(y[:i] > y[i])
        right_higher = np.flatnonzero(y[i + 1:] > y[i])
        lo = left_higher[-1] if left_higher.size else 0
        hi = i + 1 + right_higher[0] if right_higher.size else y.size - 1
        base = max(y[lo:i + 1].min(), y[i:hi + 1].min())
        height = y[i] - base
        if height < min_height * span:
            continue
        half = base + height / 2
        a = i - np.argmax(y[:i + 1][::-1] < half)
        b = i + np.argmax(y[i:] < half)
        if a == i or b == i:
            width = float("nan")
        else:
            width = np.interp(half, [y[b], y[b - 1]], [x[b], x[b - 1]]) - np.interp(half, [y[a], y[a + 1]], [x[a], x[a + 1]])
        p, q, r = y[i - 1], y[i], y[i + 1]
        bend = p - 2 * q + r
        shift = 0.5 * (p - r) / bend if bend else 0.0
        found.append((float(x[i] + shift * (x[i + 1] - x[i - 1]) / 2), float(height), float(width)))
    return sorted(found, key=lambda peak: -peak[1])[:limit]


def _bands(curve: Curve, config: dict[str, Any], unit: str) -> None:
    """Band positions and widths. In transmittance a band is a minimum."""
    inverted = "transmittance" in curve.y_title.lower()
    y = -curve.y if inverted else curve.y
    name = {"XPS": "Peak", "Solid-state NMR": "Peak"}.get(curve.section, "Band")
    for n, (position, _, width) in enumerate(find_peaks(curve.x, y, config["max_peaks"]), 1):
        curve.metrics.append((f"{name} {n} position", position, unit))
        if curve.section != "Solid-state NMR":
            curve.metrics.append((f"{name} {n} FWHM", width, unit))


def _xps(curve: Curve, unit: str) -> None:
    x, y = curve.x, curve.y
    top = float(x[np.argmax(y)])
    curve.metrics.append(("Energy of the maximum", top, unit))
    peaks = find_peaks(x, y, y.size)
    if peaks:
        width = min(peaks, key=lambda p: abs(p[0] - top))[2]
        curve.metrics.append(("FWHM estimate at the maximum", width, unit))


def _epr(curve: Curve) -> None:
    x, y = curve.x, curve.y
    high, low = int(np.argmax(y)), int(np.argmin(y))
    curve.metrics += [("Field at maximum", float(x[high]), "mT"), ("Field at minimum", float(x[low]), "mT")]
    a, b = sorted((high, low))
    middle = y[a:b + 1] - (y[high] + y[low]) / 2
    crossing = np.flatnonzero(np.diff(np.sign(middle)) != 0)
    if not crossing.size:
        return
    if np.ptp(x[a + crossing]) > 0.2 * abs(x[b] - x[a]):      # hyperfine or overlapping lines
        curve.warnings.append("more than one line lies between the maximum and the minimum: no width or g is given")
        return
    curve.metrics.append(("Peak-to-peak width", float(abs(x[low] - x[high])), "mT"))
    i = a + int(crossing[0])
    step = y[i + 1] - y[i]
    zero = float(x[i] + (x[i + 1] - x[i]) * (middle[i - a] / -step if step else 0.0))
    curve.metrics.append(("Zero crossing", zero, "mT"))
    frequency = curve.meta.get("mw_freq_ghz")
    if frequency and zero > 0:
        curve.metrics.append(("g at the zero crossing", 71.447731 * float(frequency) / zero, ""))


def analyse(curve: Curve, config: dict[str, Any]) -> None:
    x, y, out = curve.x, curve.y, curve.metrics
    unit = (re.search(r"\(([^)]*)\)$", curve.x_title) or [None, ""])[1]
    if curve.is_fit:
        out.append(("Rw (unweighted, recomputed)", float(np.sqrt(np.sum(curve.residual**2) / np.sum(y**2))), ""))
        out.append(("Mean residual", float(curve.residual.mean()), ""))
        if curve.given_diff is not None:
            tolerance = 1e-3 * float(np.ptp(y))
            if min(np.ptp(curve.given_diff - s * curve.residual) for s in (1, -1)) > tolerance:
                curve.warnings.append("difference column in the file is not obs - calc; it was recomputed")
        return
    if curve.section == "Diffraction":
        wavelength = config["wavelength_A"]
        real = ~spike_mask(y, curve.sigma)       # a flagged glitch stays in the plot but is not a peak
        for n, (position, _, width) in enumerate(find_peaks(x[real], y[real], config["max_peaks"]), 1):
            out.append((f"Peak {n} position", position, unit))
            out.append((f"Peak {n} FWHM", width, unit))
            if wavelength and "2θ" in curve.x_title:
                out.append((f"Peak {n} d", wavelength / (2 * np.sin(np.radians(position / 2))), "Å"))
    elif curve.section == "XPS":
        _xps(curve, unit)
    elif curve.section == "EPR":
        _epr(curve)
    elif curve.section in NEW_SECTIONS:
        _bands(curve, config, unit)
    elif curve.kind in ("sq", "fq"):
        tail = y[x >= x[0] + 0.8 * (x[-1] - x[0])]
        target = 1.0 if curve.kind == "sq" else 0.0
        out.append(("Highest measured Q", float(x[-1]), unit))
        out.append((f"Mean over top 20% of Q (expect {target:g})", float(tail.mean()), ""))
    elif curve.kind in ("gr", "lorch.gr"):
        inside = x > 1.0
        if inside.sum() > 3:
            peaks = sorted(find_peaks(x[inside], y[inside], 40, 0.1))[:3]
            out += [(f"G(r) peak {n} position", p[0], "Å") for n, p in enumerate(peaks, 1)]
        if curve.qmax:
            out.append(("Resolution pi/Qmax", float(np.pi / curve.qmax), "Å"))
    elif curve.kind == "nor":
        i = int(np.argmax(np.gradient(y, x)))
        out.append(("Edge energy (steepest rise)", float(x[i]), "eV"))
        out.append(("White line maximum", float(y.max()), ""))
        out.append(("White line energy", float(x[np.argmax(y)]), "eV"))
    elif curve.kind == "chir_mag":
        inside = (x >= 1) & (x <= 4)
        if inside.any():
            out.append(("Strongest |χ(R)| peak, not phase corrected", float(x[inside][np.argmax(y[inside])]), "Å"))
    elif curve.section == ECHEM and "Current" in curve.y_title:
        out += [("Highest current", float(y.max()), "mA"), ("Lowest current", float(y.min()), "mA")]
    elif curve.section == ECHEM:
        out += [("Duration", float(x[-1] - x[0]), "s"), ("Potential change", float(y[-1] - y[0]), "V")]
    if not out:
        out += [("Maximum", float(y.max()), ""), ("x at maximum", float(x[np.argmax(y)]), unit)]


# ---- plan the graphs -------------------------------------------------------

def _limits(figure: Figure) -> None:
    figure.x_reversed = figure.curves[0].x_reversed
    pairs = [figure.arrays(item) for item in figure.series]
    figure.x_range = nice_range(min(p[0].min() for p in pairs), max(p[0].max() for p in pairs))
    low, high = min(p[1].min() for p in pairs), max(p[1].max() for p in pairs)
    pad = 0.04 * (high - low)
    figure.y_range = nice_range(low - pad, high + pad)


def plan(curves: list[Curve], config: dict[str, Any]) -> tuple[list[Figure], list[Panel]]:
    figures: list[Figure] = []

    def add(title: str, group: list[Curve], series: list[Series]) -> None:
        n = len(figures) + 1
        first = group[0]
        figure = Figure(f"G{n:03}", f"G{n:03}", title, "Fits" if first.is_fit else first.section,
                        group, series, first.x_title, first.y_title)
        _limits(figure)
        figures.append(figure)

    names = {"xye": "Diffraction patterns", "xy": "Diffraction patterns (xy)", "iq": "I(Q)", "sq": "S(Q)", "fq": "F(Q)",
             "gr": "G(r)", "lorch.gr": "G(r), Lorch", "nor": "Normalised absorption", "nder": "Absorption derivative",
             "chik3": "EXAFS k³χ(k)", "chir_mag": "EXAFS |χ(R)|", "chir_re": "EXAFS Re χ(R)",
             "uvvis": "UV-vis spectra", "xps": "XPS", "ftir": "FTIR spectra", "raman": "Raman spectra",
             "nmr": "NMR spectra", "epr.cw": "EPR spectra",
             "echem.cv": "Cyclic voltammetry", "echem.lsv": "Linear sweep voltammetry", "echem.cp": "Chronopotentiometry"}
    groups: dict[tuple, list[Curve]] = {}
    order = ["Diffraction", "Total scattering", *NEW_SECTIONS, "XAS", ECHEM]
    rank = {section: i for i, section in enumerate(order)}
    ranked = sorted(curves, key=lambda c: (c.is_fit, rank.get(c.section, len(order))))
    for curve in ranked:
        if curve.is_fit:
            groups[("fit", curve.source)] = [curve]
        else:
            groups.setdefault((curve.section, curve.kind, curve.qmax if curve.kind != "iq" else None,
                               curve.x_title, curve.y_title, curve.group), []).append(curve)
    size = max(1, int(config["max_curves_per_graph"]))
    for key, group in groups.items():
        if key[0] == "fit":
            label = group[0].label
            add(f"Fit: {label}", group, [Series(0, "obs", OBS_COLOR, "Observed"), Series(0, "calc", CALC_COLOR, "Calculated"),
                                         Series(0, "diff", DIFF_COLOR, "Obs - calc")])
            continue
        title = names.get(key[1], f"{key[4]} against {key[3]}")
        if key[5]:
            title += f", {key[5]}"
        if key[2]:
            title += f", Qmax = {key[2]:g} Å⁻¹"
        labels = [c.label for c in group]
        for curve in group:      # same file name in two folders: say which is which
            if labels.count(curve.label) > 1 and "/" in curve.source:
                parts = curve.source.split("/")
                nmr = len(parts) > 4 and parts[-1].lower() == "1r"      # sample/expno/pdata/procno/1r
                curve.label = f"{parts[-5 if nmr else -2]}/{curve.label}"
        labels = [c.label for c in group]
        for curve in group:      # and the same name with two extensions, or two processings of one NMR experiment
            if labels.count(curve.label) > 1:
                curve.label += f" [{curve.path.suffix[1:] or curve.path.parent.name}]"
        for i in range(0, len(group), size):
            part = group[i:i + size]
            suffix = f" ({i // size + 1})" if len(group) > size else ""
            add(title + suffix, part, [Series(j, "line", SAMPLE_COLORS_B[j % len(SAMPLE_COLORS_B)], c.label)
                                       for j, c in enumerate(part)])
    panels: list[Panel] = []
    for section in dict.fromkeys(f.section for f in figures):
        group = [f for f in figures if f.section == section]
        for i in range(0, len(group), 4):
            part = tuple(group[i:i + 4])
            if len(part) < 2:
                continue
            n = len(panels) + 1
            suffix = f" ({i // 4 + 1})" if len(group) > 4 else ""
            panels.append(Panel(f"Panel{n:02}", f"Panel{n:02}", f"{section}: overview{suffix}", section, part,
                                1 if len(part) == 2 else 2, 2))
    return figures, panels


def _experiment(path: Path, root: Path) -> Path | None:
    """The Bruker NMR experiment folder a file belongs to, if any."""
    for folder in list(path.parents)[:3]:
        if (folder / "acqus").is_file():
            return folder
        if folder == root:
            break
    return None


def _refused(path: Path, root: Path, error: Exception) -> str:
    reason = " ".join(str(error).split())
    text = path.read_bytes()[:20000].decode("utf-8", "replace") if path.is_file() else ""
    if re.search(r"^\s*-?\d+,\d+[\s;]+-?\d+,\d", text, re.M):
        reason = "decimal commas; export the file again with decimal points"
    return reason


def process(root: Path, config: dict[str, Any], exclude: Path | None = None):
    """Returns curves, skipped files (source, reason), figures and panels."""
    for result in load_plugins():
        if not result.ok:
            raise RuntimeError(result.describe())
    from xbench_echem import register       # works from the source tree as well as installed
    from xbench_formats import register as register_formats
    register()
    register_formats()
    curves: list[Curve] = []
    skipped: list[tuple[str, str]] = []
    unread: dict[Path, tuple[str, str]] = {}       # one line for each Bruker experiment
    used: set[Path] = set()
    for path in find_files(root, exclude):
        source = path.relative_to(root).as_posix()
        if _override(source, config) == "ignore":
            skipped.append((source, "set to ignore in file_types"))
            continue
        found = _identify(path, root, config)
        experiment = _experiment(path, root)
        suffix = path.suffix.lower()
        if found.status == "companion":
            continue
        if found.status in ("ambiguous", "unreadable"):
            reason = found.hint if found.status == "unreadable" else f"{found.reason}. {found.hint}"
            if experiment:
                unread.setdefault(experiment, (source, reason))
            else:
                skipped.append((source, reason))
            continue
        plain = found.status == "unknown" or found.kind == "table"
        if plain and experiment and suffix not in LISTED_SUFFIXES:
            continue
        if found.status == "unknown" and _kind(path) is None and suffix not in LISTED_SUFFIXES:
            if suffix and suffix not in QUIET_SUFFIXES:
                skipped.append((source, "not a file type this workflow knows; export it as text"))
            continue
        if found.kind == "table" and suffix not in PLAIN_SUFFIXES and _override(source, config) is None:
            skipped.append((source, "a table of numbers with an unfamiliar extension; rename it to .csv to plot it"))
            continue
        try:
            made = read_curves(path, root, config, found)
        except (XBenchError, ValueError, OSError) as error:
            skipped.append((source, _refused(path, root, error)))
            continue
        for curve in made:
            try:
                analyse(clean(curve, config), config)
                curves.append(curve)
                used.add(experiment)
            except (XBenchError, ValueError, OSError) as error:
                skipped.append((source, _refused(path, root, error)))
    skipped += [line for folder, line in unread.items() if folder not in used]
    figures, panels = plan(curves, config) if curves else ([], [])
    return curves, skipped, figures, panels
