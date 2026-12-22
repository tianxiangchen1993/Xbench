"""Cross-platform wtEXAFS-compatible calculation, export, and plotting core.

This module is a portable adaptation of the numerical workflow documented by
wtEXAFS 0.2.1. It deliberately has no Tkinter or pywin32 dependency so that it
can be embedded in another desktop or web GUI.

SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Optional, Sequence, Tuple

import json
import math

import numpy as np


class WaveletTransformError(ValueError):
    """Raised when input data or WT parameters are invalid."""


@dataclass(frozen=True)
class AthenaData:
    """Numeric k-space data loaded from an Athena-style text file.

    ``column_numbers`` uses the one-based column convention displayed by
    wtEXAFS. ``chi`` always has shape ``(n_k, n_spectra)``.
    """

    k: np.ndarray
    chi: np.ndarray
    column_numbers: Tuple[int, ...]
    column_labels: Tuple[str, ...] = ()
    source_path: Optional[Path] = None
    source_k_weight: Optional[int] = None

    def __post_init__(self) -> None:
        k = np.asarray(self.k, dtype=float)
        chi = np.asarray(self.chi, dtype=float)
        if chi.ndim == 1:
            chi = chi[:, np.newaxis]
        if k.ndim != 1 or chi.ndim != 2 or len(k) != chi.shape[0]:
            raise WaveletTransformError("k and chi arrays have incompatible shapes")
        labels = self.column_labels or tuple("column_{}".format(number) for number in self.column_numbers)
        if len(labels) != chi.shape[1] or len(self.column_numbers) != chi.shape[1]:
            raise WaveletTransformError("column metadata do not match the selected chi(k) data")
        object.__setattr__(self, "k", k)
        object.__setattr__(self, "chi", chi)
        object.__setattr__(self, "column_labels", tuple(str(label) for label in labels))


@dataclass(frozen=True)
class WTInputInfo:
    """Column and k-grid information used to initialise the GUI safely."""

    path: Path
    column_labels: Tuple[str, ...]
    row_count: int
    suggested_k_column: int
    suggested_chi_columns: Tuple[int, ...]
    k_min: float
    k_max: float
    delta_k: float
    source_k_weight: Optional[int]


@dataclass(frozen=True)
class WTConfig:
    """Parameters for a wtEXAFS-compatible continuous wavelet transform.

    ``k_weight`` is the additional weighting applied by the program. For a
    ``*.chik3`` file that already contains k3-weighted chi(k), use the default
    value 0.
    """

    k_min: Optional[float] = None
    k_max: Optional[float] = None
    delta_k: Optional[float] = None
    r_min: float = 0.5
    r_max: float = 4.0
    delta_r: Optional[float] = None
    k_weight: int = 0
    wavelet: str = "morlet"
    sigma: float = 1.0
    eta: float = 10.0
    n_order: float = 100.0
    taper_half_width: float = 0.5
    zero_padding: float = 10.0
    compatibility_mode: bool = True


@dataclass(frozen=True)
class WTResult:
    """Wavelet-transform result in spectrum, R, k order."""

    k: np.ndarray
    r: np.ndarray
    magnitude: np.ndarray
    column_numbers: Tuple[int, ...]
    column_labels: Tuple[str, ...]
    config: WTConfig
    input_k: np.ndarray
    weighted_chi: np.ndarray
    source_path: Optional[Path] = None

    def flat_matrix(self) -> np.ndarray:
        """Return the legacy TXT layout: k, R, then one WT column per spectrum."""

        k_mesh, r_mesh = np.meshgrid(self.k, self.r)
        columns = [k_mesh.ravel(), r_mesh.ravel()]
        columns.extend(self.magnitude[i].ravel() for i in range(self.magnitude.shape[0]))
        return np.column_stack(columns)


@dataclass(frozen=True)
class WTArtifacts:
    """Files and in-memory result produced by one WT calculation."""

    result: WTResult
    txt_path: Path
    parameters_path: Path
    image_paths: Tuple[Path, ...]


def infer_input_k_weight(path: Path) -> Optional[int]:
    """Infer whether an Athena filename denotes pre-weighted chi(k)."""

    name = Path(path).name.lower()
    for weight in (3, 2, 1):
        if name.endswith((".chik{}".format(weight), ".k{}".format(weight))):
            return weight
    if name.endswith(".chik") or name.endswith(".chi"):
        return 0
    return None


def _parse_float(token: str) -> float:
    return float(token.replace("D", "E").replace("d", "e"))


def _read_athena_matrix(path: Path) -> tuple[np.ndarray, Tuple[str, ...]]:
    source = Path(path)
    if not source.is_file():
        raise WaveletTransformError("input file does not exist: {}".format(source))

    rows: list[list[float]] = []
    header_candidates: list[Tuple[str, ...]] = []
    expected_width: Optional[int] = None
    with source.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line:
                continue
            is_comment = line.startswith(("#", "!", ";", "%"))
            content = line.lstrip("#!;% ").strip() if is_comment else line
            tokens = tuple(content.replace(",", " ").split())
            if len(tokens) < 2:
                continue
            try:
                values = [_parse_float(token) for token in tokens]
            except ValueError:
                if ":" not in content:
                    header_candidates.append(tokens)
                continue
            if is_comment:
                continue
            if expected_width is None:
                expected_width = len(values)
            if len(values) != expected_width:
                raise WaveletTransformError(
                    "inconsistent numeric column count at line {}: expected {}, found {}".format(
                        line_number, expected_width, len(values)
                    )
                )
            rows.append(values)

    if len(rows) < 2:
        raise WaveletTransformError("no usable two-column k-space data were found")
    matrix = np.asarray(rows, dtype=float)
    width = matrix.shape[1]
    labels = next(
        (candidate for candidate in reversed(header_candidates) if len(candidate) == width),
        tuple("column_{}".format(index + 1) for index in range(width)),
    )
    return matrix, _unique_labels(labels)


def _unique_labels(labels: Sequence[str]) -> Tuple[str, ...]:
    output: list[str] = []
    counts: dict[str, int] = {}
    for index, raw_label in enumerate(labels, start=1):
        label = str(raw_label).strip() or "column_{}".format(index)
        count = counts.get(label, 0) + 1
        counts[label] = count
        output.append(label if count == 1 else "{}_{}".format(label, count))
    return tuple(output)


def _normalise_label(value: str) -> str:
    return "".join(character for character in value.lower() if character.isalnum())


def _suggest_columns(labels: Sequence[str]) -> tuple[int, Tuple[int, ...]]:
    normalised = tuple(_normalise_label(label) for label in labels)
    k_names = {"k", "wavevector", "wavenumber", "kinverseangstrom"}
    k_column = next((index for index, label in enumerate(normalised) if label in k_names), 0)
    ignored = {
        "e",
        "energy",
        "energyev",
        "ev",
        "index",
        "point",
        "row",
    }
    chi_columns = tuple(
        index for index, label in enumerate(normalised) if index != k_column and label not in ignored
    )
    if not chi_columns:
        chi_columns = tuple(index for index in range(len(labels)) if index != k_column)
    return k_column, chi_columns


def inspect_athena_chik(path: Path) -> WTInputInfo:
    """Inspect columns and suggest safe defaults without performing a WT."""

    source = Path(path)
    matrix, labels = _read_athena_matrix(source)
    k_column, chi_columns = _suggest_columns(labels)
    k = matrix[:, k_column]
    if not np.isfinite(k).all() or np.any(np.diff(k) <= 0):
        raise WaveletTransformError("the suggested k column must be finite and strictly increasing")
    return WTInputInfo(
        path=source,
        column_labels=labels,
        row_count=len(matrix),
        suggested_k_column=k_column,
        suggested_chi_columns=chi_columns,
        k_min=float(k[0]),
        k_max=float(k[-1]),
        delta_k=float(k[1] - k[0]),
        source_k_weight=infer_input_k_weight(source),
    )


def read_athena_chik(
    path: Path,
    k_column: Optional[int] = None,
    chi_columns: Optional[Sequence[int]] = None,
) -> AthenaData:
    """Read an Athena ``.chi/.chik/.chik2/.chik3`` or plain text file.

    Parameters use zero-based column indices. Header and comment lines are
    ignored. Numeric rows must have a stable number of columns, finite values,
    and a strictly increasing, evenly spaced k grid.
    """

    source = Path(path)
    matrix, labels = _read_athena_matrix(source)
    n_columns = matrix.shape[1]
    suggested_k, suggested_chi = _suggest_columns(labels)
    k_column = suggested_k if k_column is None else k_column
    if not 0 <= k_column < n_columns:
        raise WaveletTransformError("k column is outside the input table")
    selected = tuple(chi_columns) if chi_columns is not None else suggested_chi
    if not selected:
        raise WaveletTransformError("at least one chi(k) column must be selected")
    if len(set(selected)) != len(selected) or k_column in selected:
        raise WaveletTransformError("chi(k) columns must be unique and distinct from k")
    if any(index < 0 or index >= n_columns for index in selected):
        raise WaveletTransformError("a selected chi(k) column is outside the input table")

    k = matrix[:, k_column]
    chi = matrix[:, selected]
    if not np.isfinite(k).all() or not np.isfinite(chi).all():
        raise WaveletTransformError("input contains NaN or infinite values")
    differences = np.diff(k)
    if np.any(differences <= 0):
        raise WaveletTransformError("k values must be strictly increasing")
    if not np.allclose(differences, differences[0], rtol=1e-4, atol=1e-8):
        raise WaveletTransformError(
            "k spacing is not uniform; resample the Athena export before WT"
        )

    return AthenaData(
        k=k,
        chi=chi,
        column_numbers=tuple(index + 1 for index in selected),
        column_labels=tuple(labels[index] for index in selected),
        source_path=source,
        source_k_weight=infer_input_k_weight(source),
    )


def _resolve_config(config: WTConfig, k: np.ndarray) -> WTConfig:
    k_min = float(k[0] if config.k_min is None else config.k_min)
    k_max = float(k[-1] if config.k_max is None else config.k_max)
    delta_k = float(k[1] - k[0] if config.delta_k is None else config.delta_k)
    if config.delta_r is None:
        # This reproduces the default used by wtEXAFS after importing data.
        delta_r = round(math.pi / (2.0 * (20.0 + float(k[-1] - k[0]))), 3) + 0.001
    else:
        delta_r = float(config.delta_r)
    resolved = replace(
        config,
        k_min=k_min,
        k_max=k_max,
        delta_k=delta_k,
        delta_r=delta_r,
        wavelet=config.wavelet.lower().strip(),
    )
    _validate_config(resolved, k)
    return resolved


def _validate_config(config: WTConfig, k: np.ndarray) -> None:
    if config.k_min is None or config.k_max is None or config.delta_k is None:
        raise WaveletTransformError("internal error: unresolved k parameters")
    if config.delta_r is None:
        raise WaveletTransformError("internal error: unresolved R step")
    tolerance = max(abs(k[1] - k[0]), 1.0) * 1e-8
    if config.k_min < k[0] - tolerance or config.k_max > k[-1] + tolerance:
        raise WaveletTransformError("WT k range must remain inside the imported data range")
    if config.k_max <= config.k_min:
        raise WaveletTransformError("k_max must be greater than k_min")
    if config.delta_k <= 0 or config.delta_r <= 0:
        raise WaveletTransformError("delta_k and delta_r must be positive")
    if config.r_min <= 0 or config.r_max <= config.r_min:
        raise WaveletTransformError("R range must satisfy 0 < r_min < r_max")
    if config.k_weight not in (0, 1, 2, 3):
        raise WaveletTransformError("k_weight must be one of 0, 1, 2, or 3")
    if config.wavelet not in ("morlet", "cauchy"):
        raise WaveletTransformError("wavelet must be 'morlet' or 'cauchy'")
    if config.sigma <= 0 or config.eta <= 0:
        raise WaveletTransformError("Morlet sigma and eta must be positive")
    if config.n_order <= 1:
        raise WaveletTransformError("Cauchy n_order must be greater than 1")
    if config.taper_half_width <= 0 or config.zero_padding < 0:
        raise WaveletTransformError("taper width must be positive and padding non-negative")


def _legacy_hanning_window(
    k: np.ndarray,
    lower: float,
    upper: float,
    half_width: float,
) -> np.ndarray:
    """Reproduce wtEXAFS 0.2.1's index-based Hanning window exactly."""

    delta_k = float(k[1] - k[0])
    half_count = int(half_width / delta_k)
    half_range = np.arange(2 * half_count + 1)
    lower_index = int((lower - k[0]) / delta_k)
    upper_index = int((upper - k[0]) / delta_k)
    window = np.hanning(len(half_range) * 2 - 1)
    anchor_a = lower_index - half_count
    anchor_b = lower_index + half_count + 1
    anchor_c = upper_index - half_count
    anchor_d = upper_index + half_count + 1
    region_a = np.arange(0, anchor_a)
    region_b = np.arange(anchor_a, anchor_b)
    region_c = np.arange(anchor_b, anchor_c)
    region_d = np.arange(anchor_c, anchor_d)
    output = []
    j = 0
    for index in np.arange(len(k)):
        if index in region_a:
            output.append(0.0)
        elif index in region_b:
            output.append(window[j])
            j += 1
        elif index in region_c:
            output.append(1.0)
        elif index in region_d:
            output.append(window[j])
            j -= 1
        else:
            output.append(0.0)
    return np.asarray(output, dtype=float)


def _symmetric_hanning_window(
    k: np.ndarray,
    lower: float,
    upper: float,
    half_width: float,
) -> np.ndarray:
    """A corrected coordinate-based taper for optional non-compatibility mode."""

    output = np.zeros_like(k, dtype=float)
    plateau = (k >= lower + half_width) & (k <= upper - half_width)
    rising = (k >= lower - half_width) & (k < lower + half_width)
    falling = (k > upper - half_width) & (k <= upper + half_width)
    output[plateau] = 1.0
    output[rising] = 0.5 * (
        1.0 - np.cos(math.pi * (k[rising] - (lower - half_width)) / (2.0 * half_width))
    )
    output[falling] = 0.5 * (
        1.0 + np.cos(math.pi * (k[falling] - (upper - half_width)) / (2.0 * half_width))
    )
    return output


def _value_range(start: float, stop: float, step: float) -> np.ndarray:
    # The stop+step convention is intentional and matches wtEXAFS 0.2.1.
    return np.arange(start, stop + step, step, dtype=float)


def _morlet_wavelet(
    r: float,
    center: float,
    sigma: float,
    eta: float,
    k: np.ndarray,
) -> np.ndarray:
    scaled = 2.0 * r * (k - center) / eta
    coefficient = 1.0 / (math.sqrt(2.0 * math.pi) * sigma)
    return coefficient * np.exp(1j * eta * scaled) * np.exp(
        -(scaled * scaled) / (2.0 * sigma * sigma)
    )


def _cauchy_wavelet(r: float, center: float, n_order: float, k: np.ndarray) -> np.ndarray:
    scaled = 2.0 * r * (k - center) / n_order
    imaginary = 1j
    return np.power(np.exp(np.log(imaginary / (imaginary + scaled))), n_order + 1.0)


def transform(data: AthenaData, config: Optional[WTConfig] = None) -> WTResult:
    """Calculate a wtEXAFS-compatible CWT for one or more chi(k) columns."""

    resolved = _resolve_config(config or WTConfig(), data.k)
    weighted_chi = data.chi * np.power(data.k[:, np.newaxis], resolved.k_weight)
    if resolved.compatibility_mode:
        taper = _legacy_hanning_window(
            data.k, resolved.k_min, resolved.k_max, resolved.taper_half_width
        )
    else:
        taper = _symmetric_hanning_window(
            data.k, resolved.k_min, resolved.k_max, resolved.taper_half_width
        )

    extended_k = _value_range(
        resolved.k_min - resolved.zero_padding,
        resolved.k_max + resolved.zero_padding,
        resolved.delta_k,
    )
    r_values = _value_range(resolved.r_min, resolved.r_max, resolved.delta_r)
    interpolated = np.empty((len(extended_k), weighted_chi.shape[1]), dtype=float)
    for index in range(weighted_chi.shape[1]):
        interpolated[:, index] = np.interp(
            extended_k,
            data.k,
            weighted_chi[:, index] * taper,
            left=0.0,
            right=0.0,
        )

    center = (resolved.k_min + resolved.k_max) / 2.0
    if resolved.wavelet == "cauchy":
        wavelets = np.asarray(
            [_cauchy_wavelet(r, center, resolved.n_order, extended_k).conjugate() for r in r_values]
        )
        energy = np.sqrt(2.0 * r_values / resolved.n_order)
    else:
        # wtEXAFS 0.2.1 uses the Morlet sequence directly here.
        wavelets = np.asarray(
            [
                _morlet_wavelet(r, center, resolved.sigma, resolved.eta, extended_k)
                for r in r_values
            ]
        )
        energy = np.sqrt(2.0 * r_values / resolved.eta)

    signal_length = len(extended_k)
    spectrum_count = interpolated.shape[1]
    magnitude = np.empty((spectrum_count, len(r_values), signal_length), dtype=float)

    # NumPy's direct convolution is exceptionally efficient for the normal
    # Athena grid (typically 400-1200 extended k points).  FFT becomes faster
    # for high-resolution grids, so choose the engine adaptively.
    if signal_length < 1800:
        for spectrum_index in range(spectrum_count):
            for r_index, wavelet_values in enumerate(wavelets):
                coefficients = np.convolve(
                    interpolated[:, spectrum_index], wavelet_values, mode="same"
                )
                magnitude[spectrum_index, r_index] = np.abs(coefficients) * (
                    resolved.delta_k * energy[r_index]
                )
        return WTResult(
            k=extended_k,
            r=r_values,
            magnitude=magnitude,
            column_numbers=data.column_numbers,
            column_labels=data.column_labels,
            config=resolved,
            input_k=data.k.copy(),
            weighted_chi=weighted_chi.T.copy(),
            source_path=data.source_path,
        )

    # High-resolution path: batched linear convolution with the exact legacy
    # ``same`` alignment and bounded temporary memory.
    full_length = signal_length * 2 - 1
    fft_length = 1 << (full_length - 1).bit_length()
    # The signals are real.  Transforming the real and imaginary wavelet parts
    # separately with rFFT is faster and uses less temporary memory than a
    # full complex FFT, while producing the same complex convolution.
    signal_fft = np.fft.rfft(interpolated.T, n=fft_length, axis=-1)
    wavelet_real_fft = np.fft.rfft(wavelets.real, n=fft_length, axis=-1)
    wavelet_imag_fft = np.fft.rfft(wavelets.imag, n=fft_length, axis=-1)
    same_start = (signal_length - 1) // 2
    # Bound each temporary real convolution block; typical files fit in one.
    bytes_per_r = max(1, spectrum_count * fft_length * np.dtype(np.float64).itemsize)
    block_size = max(1, min(len(r_values), (24 * 1024 * 1024) // bytes_per_r))
    for start in range(0, len(r_values), block_size):
        stop = min(start + block_size, len(r_values))
        real_full = np.fft.irfft(
            signal_fft[:, np.newaxis, :] * wavelet_real_fft[np.newaxis, start:stop, :],
            n=fft_length,
            axis=-1,
        )[..., :full_length]
        imag_full = np.fft.irfft(
            signal_fft[:, np.newaxis, :] * wavelet_imag_fft[np.newaxis, start:stop, :],
            n=fft_length,
            axis=-1,
        )[..., :full_length]
        real_same = real_full[..., same_start : same_start + signal_length]
        imag_same = imag_full[..., same_start : same_start + signal_length]
        magnitude[:, start:stop] = np.hypot(real_same, imag_same) * (
            resolved.delta_k
            * energy[np.newaxis, start:stop, np.newaxis]
        )

    return WTResult(
        k=extended_k,
        r=r_values,
        magnitude=magnitude,
        column_numbers=data.column_numbers,
        column_labels=data.column_labels,
        config=resolved,
        input_k=data.k.copy(),
        weighted_chi=weighted_chi.T.copy(),
        source_path=data.source_path,
    )


def _legacy_base_name(path: Path) -> str:
    # wtEXAFS uses filename.split('.')[0], not Path.stem.
    return Path(path).name.split(".")[0]


def default_output_path(input_path: Path, output_dir: Optional[Path] = None) -> Path:
    """Return ``wt_<name>_MULTIPLE.txt`` next to the input unless overridden."""

    source = Path(input_path)
    parent = Path(output_dir) if output_dir is not None else source.parent
    return parent / "wt_{}_MULTIPLE.txt".format(_legacy_base_name(source))


def _safe_label(value: str) -> str:
    cleaned = "".join(character if character.isalnum() or character in "_-" else "_" for character in value)
    return cleaned.strip("_") or "signal"


def export_wt_txt(result: WTResult, output_path: Path) -> Path:
    """Write the legacy k/R/magnitude table with wtEXAFS-compatible formatting."""

    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    labels = tuple(_safe_label(label) for label in result.column_labels)
    parameter_header = (
        "WT.Parameters: columns={}; wavelet={}; k_weight={}; sigma={}; eta={}; n_order={}".format(
            ",".join(str(number) for number in result.column_numbers),
            result.config.wavelet,
            result.config.k_weight,
            result.config.sigma,
            result.config.eta,
            result.config.n_order,
        )
    )
    header = parameter_header + "\n" + "k R " + " ".join(labels)
    temporary = destination.with_name(destination.name + ".tmp")
    try:
        np.savetxt(
            temporary,
            result.flat_matrix(),
            fmt="%f",
            delimiter=" ",
            comments="# ",
            header=header,
        )
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def export_parameters_json(result: WTResult, output_path: Path) -> Path:
    """Save a reproducibility sidecar without changing the legacy TXT file."""

    destination = Path(output_path)
    payload = asdict(result.config)
    payload["columns"] = list(result.column_numbers)
    payload["column_labels"] = list(result.column_labels)
    payload["source_k_weight"] = infer_input_k_weight(result.source_path) if result.source_path else None
    payload["source"] = str(result.source_path) if result.source_path else None
    temporary = destination.with_name(destination.name + ".tmp")
    try:
        temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def plot_wt(
    result: WTResult,
    spectrum_index: int = 0,
    ax=None,
    cmap: str = "rainbow",
    filled_levels: int = 30,
    line_levels: int = 0,
    title: Optional[str] = None,
):
    """Draw one k-R WT magnitude map and return ``(figure, axes)``."""

    if not 0 <= spectrum_index < result.magnitude.shape[0]:
        raise WaveletTransformError("spectrum index is outside the WT result")
    if ax is None:
        from matplotlib.figure import Figure

        figure = Figure(figsize=(7.2, 5.2), dpi=100, constrained_layout=True)
        ax = figure.add_subplot(111)
    else:
        figure = ax.figure
    values = result.magnitude[spectrum_index]
    filled = ax.pcolormesh(result.k, result.r, values, shading="auto", cmap=cmap, rasterized=True)
    if line_levels > 0:
        k_mesh, r_mesh = np.meshgrid(result.k, result.r)
        ax.contour(
            k_mesh,
            r_mesh,
            values,
            line_levels,
            colors="white",
            linewidths=0.6,
            alpha=0.75,
        )
    ax.set_xlim(result.config.k_min, result.config.k_max)
    ax.set_ylim(result.config.r_min, result.config.r_max)
    ax.set_xlabel("k (A^-1)")
    ax.set_ylabel("R (A)")
    if title is None:
        source_name = result.source_path.name if result.source_path else "WT-EXAFS"
        title = "{} | {}".format(source_name, result.column_labels[spectrum_index])
    ax.set_title(title)
    colorbar = figure.colorbar(filled, ax=ax, pad=0.02)
    colorbar.set_label("Magnitude |W(R,k)|")
    return figure, ax


def transform_file(
    input_path: Path,
    config: Optional[WTConfig] = None,
    output_path: Optional[Path] = None,
    k_column: Optional[int] = None,
    chi_columns: Optional[Sequence[int]] = None,
) -> Tuple[WTResult, Path]:
    """Load, transform, and export a file in one call."""

    data = read_athena_chik(input_path, k_column=k_column, chi_columns=chi_columns)
    result = transform(data, config=config)
    destination = output_path or default_output_path(input_path)
    return result, export_wt_txt(result, destination)


def write_wt_artifacts(
    input_path: Path,
    config: Optional[WTConfig] = None,
    output_dir: Optional[Path] = None,
    k_column: Optional[int] = None,
    chi_columns: Optional[Sequence[int]] = None,
    cmap: str = "magma",
    dpi: int = 300,
    export_images: bool = True,
) -> WTArtifacts:
    """Calculate WT data and write deterministic, overwrite-safe artifacts.

    The desktop GUI sets ``export_images=False`` because the in-memory result
    is already displayed immediately.  PNG/PDF export remains available on
    demand, which avoids expensive duplicate rendering after every run.
    """

    txt_path = default_output_path(input_path, output_dir=output_dir)
    result, txt_path = transform_file(
        input_path,
        config=config,
        output_path=txt_path,
        k_column=k_column,
        chi_columns=chi_columns,
    )
    parameters_path = export_parameters_json(
        result, txt_path.with_name(txt_path.stem + "_parameters.json")
    )
    image_paths: list[Path] = []
    if export_images:
        for index, label in enumerate(result.column_labels):
            figure, _axis = plot_wt(result, spectrum_index=index, cmap=cmap)
            suffix = "" if len(result.column_labels) == 1 else "_{}".format(_safe_label(label))
            image_path = txt_path.with_name(txt_path.stem + suffix + ".png")
            figure.savefig(image_path, dpi=int(dpi), bbox_inches="tight")
            figure.clear()
            image_paths.append(image_path)
    return WTArtifacts(
        result=result,
        txt_path=txt_path,
        parameters_path=parameters_path,
        image_paths=tuple(image_paths),
    )
