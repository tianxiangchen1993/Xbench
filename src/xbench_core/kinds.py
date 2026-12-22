"""The data-kind registry: what a file is, and how its axes are labelled.

This merged the three original classifiers into one table:

* ``origin_total_scattering._kind_for`` / ``._spec_for``  (seven total-scattering
  extensions, axis titles, reference lines)
* ``topas_multiphase_core.detect_axis_kind``  (XRD vs ND)
* ``xafs_software.discovery``  (nine Athena/Artemis file roles)

The table is now **open**.  :class:`Technique` and :class:`DataKind` are
:class:`~xbench_core.registry.OpenEnum`\\ s, and a technique plugin adds rows
with :func:`register_technique` / :func:`register_kind` — no edit to core, to a
reader, or to discovery.  XAS, XRD and total scattering are registered the same
way, by :mod:`xbench_core.builtin_kinds`, when this module is imported.

A kind is recognised by, in order: a filename pattern, then its longest
matching suffix, then — only for suffixes a plugin has asked to inspect, such
as ``.csv`` or ``.txt`` — a content sniffer (:func:`sniff_kind`).
"""

from __future__ import annotations

import fnmatch
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from .registry import OpenEnum, RegistrationError
from .units import AXIS_LABELS

__all__ = [
    "Technique",
    "DataKind",
    "KindSpec",
    "SPECS",
    "Sniffer",
    "RegistrationError",
    "register_technique",
    "register_kind",
    "register_sniffer",
    "unregister_kind",
    "kind_for_path",
    "sniff_kind",
    "classify",
    "register_content_reader",
    "unregister_content_reader",
    "content_answer",
    "content_signals",
    "spec_for",
    "known_suffix",
]


class Technique(OpenEnum):
    """A measurement technique.  Built-in: XAS, XRD, ND, TotalScattering."""


class DataKind(OpenEnum):
    """One kind of curve file, e.g. ``DataKind.GR`` for a ``.gr`` G(r)."""


@dataclass(frozen=True, slots=True)
class KindSpec:
    """Everything the platform needs to know about one kind of curve."""

    kind: DataKind
    technique: Technique
    x_axis: str                      # key into units.AXIS_LABELS
    y_label: str
    min_columns: int
    exact_columns: int | None = None  # fgr must be exactly 4
    column_names: tuple[str, ...] = ()
    reference_line: float | None = None   # horizontal guide, e.g. y = 1 for S(Q)
    qmax_relevant: bool = False
    description: str = ""
    #: Lower-case suffixes, dot included.  The longest match across all kinds
    #: wins, so ``.lorch.gr`` beats ``.gr``.
    suffixes: tuple[str, ...] = ()
    #: ``fnmatch`` patterns on the lower-cased file name, checked before any
    #: suffix — for tools that encode the role in a fixed name
    #: (``wt_marked_MULTIPLE.txt``) rather than in the extension.
    filename_patterns: tuple[str, ...] = ()
    #: Plot the x axis high → low: ppm, binding energy, wavenumber.
    x_reversed: bool = False


SPECS: dict[DataKind, KindSpec] = {}

#: ``sniff(path, head) -> confidence`` in ``[0, 1]``; ``head`` is the start of
#: the file decoded as text.  A sniffer never raises on odd input: anything it
#: cannot read is simply "not mine".
Sniffer = Callable[[Path, str], float]

#: Minimum confidence for a sniffer to claim a file.
SNIFF_THRESHOLD = 0.5

_SNIFFERS: list[tuple[frozenset[str], DataKind, Sniffer]] = []

# Longest suffix first; rebuilt whenever a kind is registered.
_SUFFIX_MAP: tuple[tuple[str, DataKind], ...] = ()


def register_technique(name: str, value: str) -> Technique:
    """Add a technique, e.g. ``register_technique("XPS", "XPS")``."""
    return Technique.register(name, value)


def register_kind(
    *,
    name: str,
    value: str,
    technique: Technique | str,
    x_axis: str,
    y_label: str,
    min_columns: int,
    exact_columns: int | None = None,
    column_names: Iterable[str] = (),
    reference_line: float | None = None,
    qmax_relevant: bool = False,
    description: str = "",
    suffixes: Iterable[str] = (),
    filename_patterns: Iterable[str] = (),
    x_reversed: bool = False,
) -> DataKind:
    """Add a data kind and its spec in one step; returns the new member.

    Registering an identical kind again is a no-op.  A suffix already claimed
    by another kind is refused — two kinds sharing ``.dat`` would make the
    answer depend on which plugin happened to load first.  Ambiguous generic
    extensions belong to :func:`register_sniffer` instead.
    """
    technique = Technique(technique)   # must already be registered
    if x_axis not in AXIS_LABELS:
        raise RegistrationError(
            f"x_axis {x_axis!r} is not a known axis; register it first with "
            "units.register_axis()"
        )
    suffixes = tuple(_normalise_suffix(s) for s in suffixes)
    patterns = tuple(p.lower() for p in filename_patterns)
    if not suffixes and not patterns:
        raise RegistrationError(
            f"kind {value!r} declares no suffixes or filename patterns, so no file "
            "could ever be recognised as it (use register_sniffer for content-based "
            "detection, alongside at least one suffix or pattern)"
        )
    for suffix in suffixes:
        for claimed, owner in _SUFFIX_MAP:
            if claimed == suffix and owner != value:
                raise RegistrationError(
                    f"suffix {suffix!r} already belongs to {owner.name}"
                )

    kind = DataKind.register(name, value)
    spec = KindSpec(
        kind=kind,
        technique=technique,
        x_axis=x_axis,
        y_label=y_label,
        min_columns=min_columns,
        exact_columns=exact_columns,
        column_names=tuple(column_names),
        reference_line=reference_line,
        qmax_relevant=qmax_relevant,
        description=description,
        suffixes=suffixes,
        filename_patterns=patterns,
        x_reversed=x_reversed,
    )
    existing = SPECS.get(kind)
    if existing is not None and existing != spec:
        raise RegistrationError(f"kind {value!r} is already registered differently")
    SPECS[kind] = spec
    _rebuild_suffix_map()
    return kind


def register_sniffer(kind: DataKind | str, suffixes: Iterable[str], sniff: Sniffer) -> None:
    """Let ``sniff`` claim files with these suffixes by looking inside them.

    Idempotent for identical ``(suffixes, kind, sniff)`` registrations.
    Only files whose suffix is listed are ever opened, and only when no
    filename pattern or registered suffix already recognised them — so a scan
    of a folder with no ``.csv`` sniffers reads no ``.csv`` files.
    """
    kind = DataKind(kind)
    entry = (frozenset(_normalise_suffix(s) for s in suffixes), kind, sniff)
    if entry not in _SNIFFERS:
        _SNIFFERS.append(entry)


def unregister_kind(kind: DataKind | str) -> None:
    """Remove a kind, its spec and its sniffers.  Meant for tests."""
    kind = DataKind(kind)
    SPECS.pop(kind, None)
    _SNIFFERS[:] = [entry for entry in _SNIFFERS if entry[1] != kind]
    DataKind.unregister(kind.value)
    _rebuild_suffix_map()


def kind_for_path(path: Path | str) -> DataKind | None:
    """Classify a file by name.  Returns ``None`` when it is not a data file.

    Name-based patterns come first because TOPAS and Athena both encode role
    in the stem rather than the extension.  Never opens the file; see
    :func:`sniff_kind` for that.
    """
    name = Path(path).name.lower()
    for spec in SPECS.values():
        if any(fnmatch.fnmatchcase(name, pattern) for pattern in spec.filename_patterns):
            return spec.kind
    for suffix, kind in _SUFFIX_MAP:
        if name.endswith(suffix):
            return kind
    return None


def sniff_kind(path: Path | str, *, head_bytes: int = 8192) -> DataKind | None:
    """Ask the sniffers registered for this file's suffix; best confident answer.

    Returns ``None`` without touching the file when no sniffer wants its
    suffix.  A sniffer that raises is treated as "not mine" — one broken
    plugin must not stop a scan.
    """
    path = Path(path)
    suffix = path.suffix.lower()
    candidates = [(kind, sniff) for wanted, kind, sniff in _SNIFFERS if suffix in wanted]
    if not candidates:
        return None
    try:
        with path.open("rb") as handle:
            raw = handle.read(head_bytes)
    except OSError:
        return None
    if b"\x00" in raw:
        return None
    head = raw.decode("utf-8", errors="replace")
    best: tuple[float, DataKind | None] = (0.0, None)
    for kind, sniff in candidates:
        try:
            confidence = float(sniff(path, head))
        except Exception:  # noqa: BLE001 - a plugin's bug is not the scan's problem
            continue
        if confidence > best[0]:
            best = (confidence, kind)
    return best[1] if best[0] >= SNIFF_THRESHOLD else None


#: ``(identify, load)`` of a package that recognises files by content, or ``None``.
_CONTENT: tuple[Callable, Callable] | None = None


def register_content_reader(identify: Callable, load: Callable) -> None:
    """Install the one content reader.

    ``identify(path)`` returns an object with ``status`` ("ok", "ambiguous",
    "unreadable", "companion" or "unknown"), ``kind`` and ``plain_table``;
    ``load(path)`` returns the file's signals.
    """
    global _CONTENT
    _CONTENT = (identify, load)


def unregister_content_reader() -> None:
    """Remove the content reader.  Meant for tests."""
    global _CONTENT
    _CONTENT = None


def content_answer(path: Path | str):
    """What the content reader says about a file; ``None`` without one or if it fails."""
    if _CONTENT is None:
        return None
    try:
        return _CONTENT[0](Path(path))
    except Exception:  # noqa: BLE001 - a plugin's bug is not the scan's problem
        return None


def content_signals(path: Path | str) -> list:
    if _CONTENT is None:
        raise RuntimeError("no content reader is registered")
    return _CONTENT[1](Path(path))


def classify(path: Path | str, answer=None) -> DataKind | None:
    """The kind of a file, looking inside it when a content reader is installed."""
    answer = answer or content_answer(path)
    if answer is not None:
        if answer.status == "ok" and answer.kind in DataKind:
            return DataKind(answer.kind)
        if answer.status in ("ambiguous", "unreadable", "companion"):
            return None
    return kind_for_path(path) or sniff_kind(path)


def known_suffix(name: str) -> str:
    """The registered data suffix ``name`` ends with, or ``""``.

    Name cleaning needs this because a sample name is allowed to contain dots.
    ``Li1.2Ni0.8O2.nor`` ends in one suffix this platform knows — ``.nor`` —
    and stripping anything further would leave ``Li1``, silently merging every
    ``Li1.x`` composition into one "sample".  Longest match wins, so
    ``.lorch.gr`` beats ``.gr``.
    """
    lowered = name.lower()
    for suffix, _kind in _SUFFIX_MAP:
        if lowered.endswith(suffix):
            return name[len(name) - len(suffix):]
    return ""


def spec_for(kind: DataKind | str) -> KindSpec:
    """The registry entry for a kind.  Raises ``KeyError`` for unknown kinds."""
    return SPECS[kind]


def _normalise_suffix(suffix: str) -> str:
    suffix = suffix.lower()
    if not suffix.startswith(".") or len(suffix) < 2:
        raise RegistrationError(f"suffix {suffix!r} must look like '.ext'")
    return suffix


def _rebuild_suffix_map() -> None:
    global _SUFFIX_MAP
    pairs = [(suffix, spec.kind) for spec in SPECS.values() for suffix in spec.suffixes]
    # Stable sort: equal-length suffixes keep registration order.
    _SUFFIX_MAP = tuple(sorted(pairs, key=lambda pair: -len(pair[0])))


# XAS, XRD and total scattering register themselves exactly as a plugin would.
from . import builtin_kinds as _builtin_kinds  # noqa: E402

_builtin_kinds.register()
