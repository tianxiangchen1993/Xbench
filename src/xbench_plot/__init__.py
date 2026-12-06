"""xbench_plot — matplotlib previews driven by the platform style profile.

Separate from ``xbench_origin`` because a preview must work on a machine with
no OriginPro at all, and separate from ``xbench_app`` because a batch script
must be able to produce the same figure without a GUI.
"""

from __future__ import annotations

from xbench_core import __version__  # one number for the whole suite

from .figures import (
    Curve,
    PreviewResult,
    build_figure,
    curves_for_kind,
    plottable_kinds,
    preview_for_kind,
    save_png,
)
from .fonts import available_cjk_font, configure_cjk_fonts
from .labels import to_mathtext
from .wavelet import (
    DEFAULT_CMAP as WAVELET_DEFAULT_CMAP,
)
from .wavelet import (
    DEFAULT_K_RANGE as WAVELET_DEFAULT_K_RANGE,
)
from .wavelet import (
    DEFAULT_R_RANGE as WAVELET_DEFAULT_R_RANGE,
)
from .wavelet import WaveletPreviewResult, WaveletSpectrum, preview_wavelet, wavelet_spectra

__all__ = [
    "__version__",
    "Curve",
    "PreviewResult",
    "curves_for_kind",
    "build_figure",
    "preview_for_kind",
    "plottable_kinds",
    "save_png",
    "configure_cjk_fonts",
    "available_cjk_font",
    "to_mathtext",
    "WaveletSpectrum",
    "WaveletPreviewResult",
    "wavelet_spectra",
    "preview_wavelet",
    "WAVELET_DEFAULT_CMAP",
    "WAVELET_DEFAULT_K_RANGE",
    "WAVELET_DEFAULT_R_RANGE",
]
