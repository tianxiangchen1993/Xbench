"""The contract shared by every format module: what a detector sees and what it returns."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from xbench_core.signals import Signal

# Strength of evidence. A higher score always wins, whatever the file extension says.
SIGNATURE = 100  # file signature or a unique first line
KEYS = 80  # several format-specific header keys together
TITLES = 60  # column titles or axis units that name the measurement
SUFFIX = 40  # a specific extension and a numeric table, with nothing against it
NAME = 25  # the folder or file name names the technique; plain tables only
TABLE = 10  # a generic numeric table

MAX_LINES = 100  # only this much text is ever used to recognise a file
MAX_CURVES = 40  # a file with more spectra than this is a map or a series


@dataclass(frozen=True, slots=True)
class Head:
    """The start of a file. Detectors use this and never read further into the file."""

    path: Path
    suffix: str  # lower case, dot included; "" when there is none
    raw: bytes  # the first 4096 bytes
    size: int  # file size in bytes
    lines: tuple[str, ...] = ()  # at most MAX_LINES decoded lines; empty for binary files
    encoding: str = ""  # "" for binary files
    zip_names: tuple[str, ...] = ()  # member names when the file is a ZIP archive

    @property
    def is_binary(self) -> bool:
        return not self.encoding

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def sibling(self, *names: str) -> Path | None:
        """The first of these files that exists in the same folder, ignoring case."""
        wanted = [name.lower() for name in names]
        try:
            found = {p.name.lower(): p for p in self.path.parent.iterdir() if p.is_file()}
        except OSError:
            return None
        return next((found[name] for name in wanted if name in found), None)


@dataclass(frozen=True, slots=True)
class Match:
    score: int
    reason: str  # plain words for the cleaning log, e.g. "first line is ##TITLE"
    kind: str = ""  # registered kind value; "" when only read() can tell
    hint: str = ""  # recognised but not readable: what to export instead


@dataclass(frozen=True, slots=True)
class FormatSpec:
    id: str  # "xrd.xrdml"
    label: str  # "PANalytical XRDML"
    detect: Callable[[Head], Match | None]  # never raises on odd input
    #: Every curve in the file. Raises xbench_core.errors.DataFormatError with a useful sentence.
    #: signal.quantity is the full y title with its unit, e.g. "Transmittance (%)".
    #: signal.metadata may hold: label (added to the curve name when a file has several curves),
    #: group (curves with different groups never share a graph), warnings (list of sentences), and
    #: technique values such as nucleus, mas_rate_hz, photon_energy_ev, mw_freq_ghz, wavelength_A.
    read: Callable[[Path], list[Signal]] | None = None
    companion: bool = False  # belongs to another file (procs, .par, .DSC); not listed


@dataclass(frozen=True, slots=True)
class Identification:
    path: Path
    status: str  # "ok", "ambiguous", "unreadable", "companion" or "unknown"
    format: FormatSpec | None = None
    kind: str = ""
    score: int = 0
    reason: str = ""
    hint: str = ""
    warnings: tuple[str, ...] = ()
