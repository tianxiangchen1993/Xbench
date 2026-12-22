"""XAS edge detection and XANES window calculation.

Provides a database of K and L3 absorption edge energies and a multi-source
heuristic (:func:`resolve_xas_edge`) that determines the absorbing element
and edge type from config files, sample metadata, worksheet names, and
file-path naming conventions.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from .readers import read_table
from .utils import find_column, normalize_name


XAS_EDGE_DATABASE = {
    "K": {
        "K": 3608,
        "Ca": 4038,
        "Sc": 4492,
        "Ti": 4966,
        "V": 5465,
        "Cr": 5989,
        "Mn": 6539,
        "Fe": 7112,
        "Co": 7709,
        "Ni": 8333,
        "Cu": 8979,
        "Zn": 9659,
        "Ga": 10367,
        "Ge": 11103,
        "As": 11867,
        "Se": 12658,
        "Br": 13474,
        "Kr": 14326,
        "Rb": 15200,
        "Sr": 16105,
        "Y": 17038,
        "Zr": 17998,
        "Nb": 18986,
        "Mo": 20000,
        "Ru": 22117,
        "Rh": 23220,
        "Pd": 24350,
        "Ag": 25514,
        "Cd": 26711,
        "In": 27940,
        "Sn": 29200,
        "Sb": 30491,
        "Te": 31814,
        "I": 33169,
        "Xe": 34561,
        "Cs": 35985,
        "Ba": 37441,
        "Lu": 63314,
        "Hf": 65351,
        "Ta": 67416,
    },
    "L3": {
        "Mo": 2520,
        "Tc": 2677,
        "Ru": 2838,
        "Rh": 3004,
        "Pd": 3173,
        "Ag": 3351,
        "Cd": 3538,
        "In": 3730,
        "Sn": 3929,
        "Sb": 4132,
        "Te": 4341,
        "I": 4557,
        "Xe": 4786,
        "La": 5483,
        "Ce": 5723,
        "Pr": 5964,
        "Nd": 6208,
        "Pm": 6459,
        "Sm": 6716,
        "Eu": 6977,
        "Gd": 7243,
        "Tb": 7514,
        "Dy": 7790,
        "Ho": 8071,
        "Er": 8358,
        "Tm": 8648,
        "Yb": 8944,
        "W": 10207,
        "Re": 10535,
        "Os": 10871,
        "Ir": 11215,
        "Pt": 11564,
        "Au": 11919,
        "Hg": 12284,
        "Tl": 12658,
        "Pb": 13035,
        "Bi": 13419,
        "Po": 13814,
        "At": 14214,
        "Rn": 14619,
        "Ac": 15871,
        "Th": 16300,
        "Pa": 16733,
        "U": 17166,
        "Np": 17610,
        "Pu": 18057,
        "Am": 18510,
        "Cm": 18970,
        "Bk": 19434,
        "Cf": 19907,
        "Es": 20384,
        "Fm": 20868,
        "Md": 21357,
        "No": 21863,
    },
}

XANES_METADATA_KEY = "xanes_windows"
XANES_WINDOW_PRE_EV = 30.0
XANES_WINDOW_POST_EV = 30.0
ENERGY_EDGE_TOLERANCE_EV = max(XANES_WINDOW_PRE_EV, XANES_WINDOW_POST_EV)
ENERGY_ONLY_MAX_RANGE_EV = 1000.0
# A measured E0 pins the edge far better than the scan range does: a full EXAFS
# scan spans well over ENERGY_ONLY_MAX_RANGE_EV, which switches the range-based
# guess off entirely, but its absorption step still sits within a few eV of the
# tabulated edge.  Accept the nearest edge only when it is clearly nearest.
MEASURED_E0_TOLERANCE_EV = 15.0
MEASURED_E0_MARGIN_FACTOR = 2.0

_ELEMENT_KEYS = ("element", "measured_element", "absorbing_element", "absorber", "xas_element")
_EDGE_KEYS = ("edge", "edge_type", "absorption_edge", "xas_edge")
_ALL_ELEMENTS = sorted(
    {element for values in XAS_EDGE_DATABASE.values() for element in values},
    key=lambda element: (-len(element), element),
)
_ELEMENT_PATTERN = "|".join(re.escape(element) for element in _ALL_ELEMENTS)
_EDGE_PATTERN = r"L\s*(?:3|III)|LIII|L3|K"
_SEPARATOR_PATTERN = r"(?:\s|_|-|/|\\|\+)*"
_ELEMENT_EDGE_RE = re.compile(
    rf"(?<![A-Za-z])(?P<element>{_ELEMENT_PATTERN}){_SEPARATOR_PATTERN}"
    rf"(?P<edge>{_EDGE_PATTERN})(?:\s*[-_ ]?edge)?(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_EDGE_ELEMENT_RE = re.compile(
    rf"(?<![A-Za-z])(?P<edge>{_EDGE_PATTERN})(?:\s*[-_ ]?edge)?{_SEPARATOR_PATTERN}"
    rf"(?P<element>{_ELEMENT_PATTERN})(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_ELEMENT_ONLY_RE = re.compile(
    rf"(?<![A-Za-z])(?P<element>{_ELEMENT_PATTERN})(?![A-Za-z0-9])",
    re.IGNORECASE,
)


def get_edge_energy(element: str, edge: str) -> float:
    element = _canonical_element(element)
    edge = _canonical_edge(edge)
    if edge not in XAS_EDGE_DATABASE:
        raise KeyError(f"Unsupported XAS edge type: {edge}")
    if element not in XAS_EDGE_DATABASE[edge]:
        raise KeyError(f"Unsupported element-edge pair: {element} {edge}")
    return float(XAS_EDGE_DATABASE[edge][element])


def get_xanes_window(
    element: str,
    edge: str,
    pre: float = XANES_WINDOW_PRE_EV,
    post: float = XANES_WINDOW_POST_EV,
    e0: float | None = None,
) -> tuple[float, float]:
    e0 = get_edge_energy(element, edge) if e0 is None else float(e0)
    return e0 - pre, e0 + post


def calculate_xanes_xlim(
    energy_values: Iterable[object],
    element: str,
    edge: str,
    pre: float = XANES_WINDOW_PRE_EV,
    post: float = XANES_WINDOW_POST_EV,
    e0: float | None = None,
    emit_warning: bool = True,
) -> dict[str, Any]:
    element = _canonical_element(element)
    edge = _canonical_edge(edge)
    e0 = get_edge_energy(element, edge) if e0 is None else float(e0)
    x_min, x_max = get_xanes_window(element, edge, pre=pre, post=post, e0=e0)
    values = _finite_values(energy_values)
    data_min = min(values)
    data_max = max(values)

    warning = None
    fallback = x_max < data_min or x_min > data_max
    if fallback:
        warning = (
            f"[WARNING] XANES window for {element} {edge} "
            f"({x_min:.1f}-{x_max:.1f} eV) does not overlap with data range "
            f"({data_min:.1f}-{data_max:.1f} eV). Falling back to data range."
        )
        axis_window = (data_min, data_max)
        if emit_warning:
            print(warning)
    else:
        axis_window = (x_min, x_max)

    return {
        "element": element,
        "edge": edge,
        "e0": e0,
        "default_window_ev": [float(x_min), float(x_max)],
        "data_range_ev": [float(data_min), float(data_max)],
        "xanes_window_ev": [float(axis_window[0]), float(axis_window[1])],
        "fallback_to_data_range": fallback,
        "warning": warning,
    }


def apply_xanes_xlim(
    ax: Any,
    energy_values: Iterable[object],
    element: str,
    edge: str,
    e0: float | None = None,
) -> dict[str, Any]:
    xlim = calculate_xanes_xlim(energy_values, element, edge, e0=e0)
    ax.set_xlim(xlim["xanes_window_ev"][0], xlim["xanes_window_ev"][1])
    return xlim


def annotate_xanes_edges(result: Any, xas_config: Mapping[str, Any] | None = None) -> None:
    entries: list[dict[str, Any]] = []
    estimated_e0 = _estimated_e0_metric(result)
    for role in ("xanes", "derivative"):
        for path in result.sample.files.get(role, []):
            resolved = resolve_xas_edge(
                sample_name=result.sample.name,
                sample_root=result.sample.root,
                path=path,
                xas_config=xas_config,
                measured_e0=estimated_e0,
            )
            if resolved is None:
                result.warnings.append(
                    f"XANES edge detection skipped for {Path(path).name}: could not determine element and edge"
                )
                continue

            measured = _measured_e0_from_kspace(result, resolved["element"], resolved["edge"], xas_config)
            if measured is None:
                e0 = get_edge_energy(resolved["element"], resolved["edge"])
                e0_source = "database"
            else:
                e0, e0_path = measured
                e0_source = f"k_space:{e0_path.name}"
            window = get_xanes_window(resolved["element"], resolved["edge"], e0=e0)
            entries.append(
                {
                    "role": role,
                    "file": str(Path(path)),
                    "element": resolved["element"],
                    "edge": resolved["edge"],
                    "e0": e0,
                    "default_window_ev": [float(window[0]), float(window[1])],
                    "source": resolved["source"],
                    "e0_source": e0_source,
                }
            )
    if entries:
        result.metadata[XANES_METADATA_KEY] = entries


def _estimated_e0_metric(result: Any) -> float | None:
    """The E0 :mod:`xafs_software.analysis` already measured for this sample."""
    for metric in getattr(result, "metrics", []):
        if getattr(metric, "name", "") == "estimated_e0":
            try:
                return float(metric.value)
            except (TypeError, ValueError):
                return None
    return None


def get_xanes_entry(result: Any, path: str | Path, role: str | None = None) -> dict[str, Any] | None:
    wanted = str(Path(path))
    for entry in result.metadata.get(XANES_METADATA_KEY, []):
        if entry.get("file") != wanted:
            continue
        if role is not None and entry.get("role") != role:
            continue
        return entry
    return None


def _measured_e0_from_kspace(
    result: Any,
    element: str,
    edge: str,
    xas_config: Mapping[str, Any] | None,
) -> tuple[float, Path] | None:
    fallback: tuple[float, Path] | None = None
    for path in result.sample.files.get("k_space", []):
        path = Path(path)
        e0 = _read_kspace_e0(path)
        if e0 is None:
            continue
        if fallback is None:
            fallback = (e0, path)
        resolved = resolve_xas_edge(
            sample_name=result.sample.name,
            sample_root=result.sample.root,
            path=path,
            xas_config=xas_config,
        )
        if resolved is not None and resolved["element"] == element and resolved["edge"] == edge:
            return e0, path
    return fallback


def _read_kspace_e0(path: Path) -> float | None:
    try:
        frame = read_table(path)
        k_column = find_column(frame, ("k",))
        energy_column = find_column(frame, ("energy",))
        if k_column is None or energy_column is None:
            return None
        k_values = frame[k_column].apply(_to_float)
        energy_values = frame[energy_column].apply(_to_float)
        valid = k_values.notna() & energy_values.notna()
        if not valid.any():
            return None
        index = (k_values[valid].abs()).idxmin()
        return float(energy_values.loc[index])
    except Exception:
        return None


def resolve_xas_edge(
    sample_name: str,
    sample_root: str | Path,
    path: str | Path,
    xas_config: Mapping[str, Any] | None = None,
    worksheet_name: str | None = None,
    measured_e0: float | None = None,
) -> dict[str, str] | None:
    for element, edge, source in _edge_candidates(
        sample_name, Path(sample_root), Path(path), xas_config, worksheet_name, measured_e0
    ):
        try:
            element = _canonical_element(element)
            edge = _canonical_edge(edge)
            get_edge_energy(element, edge)
        except KeyError:
            continue
        return {"element": element, "edge": edge, "source": source}
    return None


def _edge_candidates(
    sample_name: str,
    sample_root: Path,
    path: Path,
    xas_config: Mapping[str, Any] | None,
    worksheet_name: str | None,
    measured_e0: float | None = None,
) -> Iterable[tuple[str, str, str]]:
    config_element = _element_from_mapping(xas_config) if xas_config else None
    config_edge = _edge_from_mapping(xas_config) if xas_config else None

    if xas_config:
        yield from _config_candidates(xas_config, sample_name, path)

    metadata = _read_sample_metadata(sample_root)
    if metadata:
        pair = _pair_from_mapping(metadata)
        if pair is not None:
            yield pair[0], pair[1], "metadata"

    if worksheet_name:
        yield from _text_candidates(worksheet_name, "worksheet")

    path_text = " ".join([path.name, *path.parent.parts, sample_name])
    yield from _text_candidates(path_text, "path")
    local_text = " ".join([path.name, path.stem, sample_root.name, sample_name])
    table_text, energy_values = _table_edge_context(path)
    if table_text:
        yield from _text_candidates(table_text, "columns")
        yield from _element_only_candidates(table_text, "columns")

    combined_text = f"{local_text} {table_text}".strip()
    if config_edge is not None:
        yield from _elements_with_edge_candidates(combined_text, config_edge, "config.edge+sample")
    if config_element is not None and energy_values:
        yield from _element_energy_candidates([config_element], energy_values, "config.element+energy")

    yield from _element_only_candidates(local_text, "sample")
    if energy_values:
        yield from _element_energy_candidates(
            _elements_from_text(local_text, allow_compounds=False),
            energy_values,
            "sample.energy",
        )
        yield from _element_energy_candidates(
            _elements_from_text(path_text, allow_compounds=False),
            energy_values,
            "path.energy",
        )
        if table_text:
            yield from _element_energy_candidates(
                _elements_from_text(table_text, allow_compounds=True),
                energy_values,
                "columns.energy",
            )
        yield from _energy_only_candidates(energy_values, "energy")

    # Last resort: the absorption step measured from the data itself.  This is
    # what rescues files whose header block was stripped, so they carry no
    # Element.symbol / Element.edge and no element name anywhere.
    yield from _measured_e0_candidates(measured_e0, "measured_e0")


def _config_candidates(config: Mapping[str, Any], sample_name: str, path: Path) -> Iterable[tuple[str, str, str]]:
    for section_name, keys in (
        ("files", (str(path), path.name, path.stem)),
        ("samples", (sample_name, path.parent.name)),
    ):
        section = config.get(section_name)
        if isinstance(section, Mapping):
            for key in keys:
                pair = _pair_from_value(section.get(key))
                if pair is not None:
                    yield pair[0], pair[1], f"config.{section_name}.{key}"

    pair = _pair_from_mapping(config)
    if pair is not None:
        yield pair[0], pair[1], "config"


def _element_from_mapping(data: Mapping[str, Any] | None) -> str | None:
    if not data:
        return None
    normalized = {normalize_name(key): value for key, value in data.items()}
    element = _first_value(normalized, _ELEMENT_KEYS)
    if element is not None:
        return _canonical_element(str(element))
    for key in ("xas", "xafs", "xanes"):
        nested = normalized.get(key)
        if isinstance(nested, Mapping):
            found = _element_from_mapping(nested)
            if found is not None:
                return found
    return None


def _edge_from_mapping(data: Mapping[str, Any] | None) -> str | None:
    if not data:
        return None
    normalized = {normalize_name(key): value for key, value in data.items()}
    edge = _first_value(normalized, _EDGE_KEYS)
    if edge is not None:
        return _canonical_edge(str(edge))
    for key in ("xas", "xafs", "xanes"):
        nested = normalized.get(key)
        if isinstance(nested, Mapping):
            found = _edge_from_mapping(nested)
            if found is not None:
                return found
    return None


def _read_sample_metadata(sample_root: Path) -> Mapping[str, Any] | None:
    candidates = [
        sample_root / "metadata.json",
        sample_root / "metadata.yaml",
        sample_root / "metadata.yml",
    ]
    candidates.extend(sorted(sample_root.glob("**/metadata.json")))
    candidates.extend(sorted(sample_root.glob("**/metadata.yaml")))
    candidates.extend(sorted(sample_root.glob("**/metadata.yml")))

    seen: set[Path] = set()
    for path in candidates:
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        try:
            if path.suffix.lower() == ".json":
                data = json.loads(path.read_text(encoding="utf-8"))
            else:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, Mapping):
            return data
    return None


def _pair_from_value(value: object) -> tuple[str, str] | None:
    if isinstance(value, Mapping):
        return _pair_from_mapping(value)
    if isinstance(value, str):
        candidate = next(_text_candidates(value, "config"), None)
        if candidate is not None:
            return candidate[0], candidate[1]
    return None


def _pair_from_mapping(data: Mapping[str, Any]) -> tuple[str, str] | None:
    normalized = {normalize_name(key): value for key, value in data.items()}
    element = _first_value(normalized, _ELEMENT_KEYS)
    edge = _first_value(normalized, _EDGE_KEYS)
    if element is not None and edge is not None:
        return str(element), str(edge)

    for key in ("xas", "xafs", "xanes"):
        nested = normalized.get(key)
        if isinstance(nested, Mapping):
            pair = _pair_from_mapping(nested)
            if pair is not None:
                return pair
    return None


def _text_candidates(text: str, source: str) -> Iterable[tuple[str, str, str]]:
    for regex in (_ELEMENT_EDGE_RE, _EDGE_ELEMENT_RE):
        for match in regex.finditer(text):
            yield match.group("element"), match.group("edge"), source


def _element_only_candidates(
    text: str,
    source: str,
    allow_compounds: bool = False,
) -> Iterable[tuple[str, str, str]]:
    for element in _elements_from_text(text, allow_compounds=allow_compounds):
        edge = _unique_edge_for_element(element)
        if edge is not None:
            yield element, edge, source


def _elements_with_edge_candidates(
    text: str,
    edge: str,
    source: str,
) -> Iterable[tuple[str, str, str]]:
    for element in _elements_from_text(text, allow_compounds=True):
        yield element, edge, source


def _element_energy_candidates(
    elements: Iterable[str],
    energy_values: Iterable[object],
    source: str,
) -> Iterable[tuple[str, str, str]]:
    values = _finite_values(energy_values)
    for element in dict.fromkeys(_canonical_element(item) for item in elements):
        edge = _edge_from_energy_values(element, values)
        if edge is not None:
            yield element, edge, source


def _energy_only_candidates(
    energy_values: Iterable[object],
    source: str,
) -> Iterable[tuple[str, str, str]]:
    values = _finite_values(energy_values)
    data_min = min(values)
    data_max = max(values)
    if data_max - data_min > ENERGY_ONLY_MAX_RANGE_EV:
        return

    candidates: list[tuple[float, float, str, str]] = []
    midpoint = (data_min + data_max) / 2
    for edge, elements in XAS_EDGE_DATABASE.items():
        for element, e0 in elements.items():
            range_distance = _distance_to_range(float(e0), data_min, data_max)
            if range_distance <= ENERGY_EDGE_TOLERANCE_EV:
                candidates.append((range_distance, abs(float(e0) - midpoint), element, edge))
    if not candidates:
        return

    candidates.sort()
    best = candidates[0]
    if len(candidates) > 1 and candidates[1][:2] == best[:2]:
        return
    yield best[2], best[3], source


def _measured_e0_candidates(
    measured_e0: float | None,
    source: str,
) -> Iterable[tuple[str, str, str]]:
    """Yield the tabulated edge nearest *measured_e0*, when it is unambiguous."""
    if measured_e0 is None:
        return
    try:
        e0 = float(measured_e0)
    except (TypeError, ValueError):
        return
    if not math.isfinite(e0):
        return
    ranked = sorted(
        (abs(e0 - float(energy)), element, edge)
        for edge, elements in XAS_EDGE_DATABASE.items()
        for element, energy in elements.items()
    )
    if not ranked or ranked[0][0] > MEASURED_E0_TOLERANCE_EV:
        return
    if len(ranked) > 1 and ranked[1][0] < ranked[0][0] * MEASURED_E0_MARGIN_FACTOR:
        return
    yield ranked[0][1], ranked[0][2], source


def _unique_edge_for_element(element: str) -> str | None:
    edges = [edge for edge, values in XAS_EDGE_DATABASE.items() if element in values]
    return edges[0] if len(edges) == 1 else None


def _edge_from_energy_values(element: str, energy_values: list[float]) -> str | None:
    data_min = min(energy_values)
    data_max = max(energy_values)
    midpoint = (data_min + data_max) / 2
    candidates: list[tuple[float, float, str]] = []
    for edge, values in XAS_EDGE_DATABASE.items():
        if element not in values:
            continue
        e0 = float(values[element])
        range_distance = _distance_to_range(e0, data_min, data_max)
        if range_distance <= ENERGY_EDGE_TOLERANCE_EV:
            candidates.append((range_distance, abs(e0 - midpoint), edge))
    if not candidates:
        return None
    candidates.sort()
    best = candidates[0]
    if len(candidates) > 1 and candidates[1][:2] == best[:2]:
        return None
    return best[2]


def _distance_to_range(value: float, lower: float, upper: float) -> float:
    if lower <= value <= upper:
        return 0.0
    return min(abs(value - lower), abs(value - upper))


def _table_edge_context(path: Path) -> tuple[str, list[float]]:
    try:
        frame = read_table(path)
    except Exception:
        return "", []
    column_text = " ".join(str(column) for column in frame.columns)
    try:
        energy_column = find_column(frame, ("energy",)) or _first_numeric_column(frame)
        if energy_column is None:
            return column_text, []
        numeric = frame[energy_column].apply(_to_float).dropna()
        return column_text, [float(value) for value in numeric.tolist()]
    except Exception:
        return column_text, []


def _first_numeric_column(frame: Any) -> str | None:
    try:
        numeric = frame.apply(lambda series: series.apply(_to_float), axis=0)
    except Exception:
        return None
    for column in numeric.columns:
        if numeric[column].notna().sum() >= 2:
            return str(column)
    return None


def _elements_from_text(text: str, allow_compounds: bool) -> list[str]:
    found: list[str] = []
    for match in _ELEMENT_ONLY_RE.finditer(text):
        _append_unique(found, _canonical_element(match.group("element")))
    if not allow_compounds:
        return found

    mentions: dict[str, tuple[int, int]] = {}
    for element in _ALL_ELEMENTS:
        count = 0
        first = len(text)
        for match in re.finditer(re.escape(element), text, re.IGNORECASE):
            if _is_formula_element_mention(text, match.start(), match.end(), element):
                count += 1
                first = min(first, match.start())
        if count:
            mentions[element] = (count, first)
    # the measured element usually dominates the column names (e.g. Cu in
    # Cufoil/Cu2O/CuPc/Cu1Zn9): more mentions first, earliest mention breaks ties
    for element in sorted(mentions, key=lambda el: (-mentions[el][0], mentions[el][1], el)):
        _append_unique(found, element)
    return found


def _is_formula_element_mention(text: str, start: int, end: int, element: str) -> bool:
    token = text[start:end]
    if len(element) == 1 and token != element:
        return False
    if start > 0 and text[start - 1].isalpha():
        return False
    if end >= len(text):
        return True
    next_char = text[end]
    if next_char.isdigit() or next_char.isupper() or next_char in " _-/\\+.":
        return True
    return text[end : end + 4].lower() == "foil"


def _append_unique(values: list[str], value: str) -> None:
    if value not in values:
        values.append(value)


def _first_value(values: Mapping[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = values.get(normalize_name(key))
        if value not in (None, ""):
            return value
    return None


def _canonical_element(element: str) -> str:
    value = str(element).strip()
    for known in _ALL_ELEMENTS:
        if known.lower() == value.lower():
            return known
    return value


def _canonical_edge(edge: str) -> str:
    value = re.sub(r"[\s_-]+", "", str(edge).strip().upper())
    if value == "LIII":
        value = "L3"
    return value


def _finite_values(values: Iterable[object]) -> list[float]:
    finite: list[float] = []
    for value in values:
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            finite.append(number)
    if not finite:
        raise ValueError("energy_values must contain at least one finite value")
    return finite


def _to_float(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None
