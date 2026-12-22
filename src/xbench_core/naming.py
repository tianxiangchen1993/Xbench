"""Reading sample identity and acquisition parameters out of file names.

Beamline and processing tools encode a lot in file names — ``FePtO-260-qmax30``,
``Li100_final_errors``, ``Cu3_fresh.nor``.  XBench reads what it can from the
name but treats the result as a *suggestion*: the authoritative sample identity
comes from the user-editable identity table (see ``models.SampleIdentityTable``),
because three techniques never agree on a naming convention.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .kinds import known_suffix

__all__ = [
    "TopasFileName",
    "parse_topas_name",
    "extract_qmax",
    "strip_processing_markers",
    "base_sample_name",
    "wavelet_sample_name",
    "has_lorch_marker",
    "SampleIdentityTable",
    "parse_identity_mapping",
]

# qmax20 / qmax-20 / qmax_20 / qmax 20 / qmax20.5
_QMAX_RE = re.compile(r"qmax[\s_-]*(\d+(?:\.\d+)?)", re.IGNORECASE)

DEFAULT_QMAX_MIN = 1.0
DEFAULT_QMAX_MAX = 60.0

#: Tokens that describe processing, not the sample.  Order matters: longer first.
_PROCESSING_MARKERS: tuple[str, ...] = (
    "lorch.gr",
    "x-ray_pdf_fit",
    "pdf_fit",
    "x-ray",
    "neutron",
    "final_errors",
    "errors",
    "final",
    "phase_hkl",
    "hklm_d_th2_ip",
    "x_yobs",
    "yobs_ycalc_and_difference",
    "marked",
    "lorch",
)


def extract_qmax(
    *labels: str,
    min_value: float = DEFAULT_QMAX_MIN,
    max_value: float = DEFAULT_QMAX_MAX,
) -> float | None:
    """Q_max [Å⁻¹] read from a file name or sheet label.

    Returns ``None`` when absent or physically implausible.  A ``None`` here
    is a prompt to ask the user, not a licence to plot without Q_max: the
    resolution limit 2π/Q_max cannot be drawn without it.
    """
    for label in labels:
        if not label:
            continue
        match = _QMAX_RE.search(label)
        if not match:
            continue
        value = float(match.group(1))
        if min_value <= value <= max_value:
            return value
    return None


def has_lorch_marker(*labels: str) -> bool:
    """True when the name says a Lorch modification was applied."""
    return any("lorch" in (label or "").lower() for label in labels)


#: A marker only counts when it is a whole token.  Without these guards
#: ``Final100`` lost its ``Final`` and became the sample ``100``, and
#: ``NeutronOxide`` became ``Oxide`` — the substring search could not tell a
#: processing token from the middle of a composition.  ``_``, ``-`` and ``.``
#: are separators here, so ``Li100_final_errors`` still matches.
_MARKER_LEFT = r"(?<![0-9A-Za-z])"
_MARKER_RIGHT = r"(?![0-9A-Za-z])"

_MARKER_RES: tuple[re.Pattern[str], ...] = tuple(
    re.compile(_MARKER_LEFT + re.escape(marker) + _MARKER_RIGHT, re.IGNORECASE)
    for marker in _PROCESSING_MARKERS
)


def _drop_plausible_qmax(text: str) -> str:
    """Remove ``qmax<N>`` only when N could actually be a Q_max.

    :func:`extract_qmax` refuses 2026 as a Q_max; stripping it here anyway
    would have made the two functions disagree about the same file name, so
    ``run_qmax2026`` kept a sample name the scan could not explain.
    """

    def replace(match: re.Match[str]) -> str:
        value = float(match.group(1))
        if DEFAULT_QMAX_MIN <= value <= DEFAULT_QMAX_MAX:
            return ""
        return match.group(0)

    return _QMAX_RE.sub(replace, text)


def strip_processing_markers(stem: str) -> str:
    """Remove Q_max and processing tokens, leaving the sample part of a stem."""
    text = _drop_plausible_qmax(stem)
    for pattern in _MARKER_RES:
        text = pattern.sub("", text)
    # Collapse the separators left behind by the deletions.
    text = re.sub(r"[_\-.\s]{2,}", "_", text)
    return text.strip("_-. ")


@dataclass(frozen=True, slots=True)
class TopasFileName:
    """The three things a TOPAS export name encodes.

    ``Li100_XRD_Li2MnO3_hklm_d_Th2_Ip.txt`` carries the sample, the radiation,
    and the phase.  Without splitting them the phase name becomes part of the
    sample id and every phase turns into its own "sample", which breaks the
    grouping the correlation view depends on.
    """

    sample: str
    method: str = ""     # "XRD" | "ND" | ""
    phase: str = ""      # phase label from a per-phase reflection list


# Li100_XRD_Li2MnO3_hklm_d_Th2_Ip.txt / Li130_ND_NCM111_hklm_d_Th2_Ip.txt
_TOPAS_PHASE_RE = re.compile(
    r"^(?P<sample>.+?)_(?P<method>XRD|ND)_(?P<phase>.+?)_hklm_d_Th2_Ip$",
    re.IGNORECASE,
)
# Li100_final_errors_X_Yobs / Li100_final_Yobs_Ycalc_and_Difference
_TOPAS_METHOD_RE = re.compile(r"^(?P<sample>.+?)_(?P<method>XRD|ND)_", re.IGNORECASE)


def parse_topas_name(stem: str) -> TopasFileName | None:
    """Split a TOPAS export stem into sample / method / phase.

    Returns ``None`` when the stem does not look like a TOPAS export, so the
    caller can fall back to the generic name cleaner.
    """
    match = _TOPAS_PHASE_RE.match(stem)
    if match:
        return TopasFileName(
            sample=strip_processing_markers(match["sample"]) or match["sample"],
            method=match["method"].upper(),
            phase=match["phase"],
        )
    match = _TOPAS_METHOD_RE.match(stem)
    if match:
        return TopasFileName(
            sample=strip_processing_markers(match["sample"]) or match["sample"],
            method=match["method"].upper(),
        )
    return None


#: A trailing ``.xxx`` is an extension only if it starts with a letter.  This
#: is what protects stoichiometric names: the tail of ``Li1.2Ni0.8O2`` is
#: ``.8O2``, which starts with a digit and is therefore part of the formula.
_EXTENSION_RE = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,5}$")


def _bare_stem(path: Path) -> str:
    """Strip the file's data suffix — and nothing else.

    Sample names in this field contain decimal points routinely
    (``Li1.2Ni0.8O2``, ``Na0.44MnO2``), and the previous version peeled
    suffixes in a loop until none was left, so those became ``Li1`` and
    ``Na0``.  Different compositions then collapsed into one group and were
    reported as a single sample measured by several techniques — the quietest
    possible way to get a cross-technique comparison wrong.

    So exactly one suffix comes off: a registered data suffix if the name ends
    with one (``.lorch.gr`` included), otherwise one conventional extension.
    """
    name = path.name
    suffix = known_suffix(name)
    if suffix:
        return name[: -len(suffix)]
    match = _EXTENSION_RE.search(name)
    if match and match.start() > 0:
        return name[: match.start()]
    return name


def base_sample_name(path: Path | str) -> str:
    """Best-effort sample name for a data file.

    ``FePtO-260-qmax30.lorch.gr`` → ``FePtO-260``;
    ``Li100_final_errors_X_Yobs.xy`` → ``Li100``;
    ``Li100_XRD_Li2MnO3_hklm_d_Th2_Ip.txt`` → ``Li100`` (the phase is metadata,
    not a separate sample).
    """
    stem = _bare_stem(Path(path))
    topas = parse_topas_name(stem)
    if topas is not None:
        return topas.sample
    cleaned = strip_processing_markers(stem)
    return cleaned or stem


#: Folder names that describe a processing category, not a sample — walked
#: past when a file's own name carries no sample information.  Lower-case;
#: matched case-insensitively.
_NON_SAMPLE_FOLDER_NAMES = frozenset({
    "wt", "wavelet", "wavelets", "wt-exafs", "xanes", "exafs",
    "raw", "processed", "output", "results", "data", "athena", "artemis",
})


def wavelet_sample_name(path: Path | str) -> str:
    """Best-effort sample name for a WT-EXAFS export, from its *folder*.

    ``wt_marked_MULTIPLE.txt`` is Athena's fixed default export name — every
    sample's wavelet transform is written under that exact same literal
    filename, because Athena always calls its own export ``marked``.  Parsing
    the filename the way :func:`base_sample_name` does for ``SampleA.nor``
    finds no sample in it at all (only the processing markers ``marked`` and
    the wavelet code's own ``MULTIPLE`` suffix survive, e.g. ``wt_MULTIPLE``)
    — the one reliable signal left is the directory the file lives in, so this
    walks up past any processing-category folder (``WT``, ``wavelet``, …) to
    the first ancestor that looks like an actual sample folder.
    """
    for ancestor in Path(path).parents:
        name = ancestor.name
        if not name or name.lower() in _NON_SAMPLE_FOLDER_NAMES:
            continue
        return name
    return ""


class SampleIdentityTable:
    """User-editable map from detected names to the authoritative sample id.

    Origin-draw's ``source=target`` mapping and TOPAS's ``extract_sample`` each
    solved half of this.  One table now binds all techniques to one
    ``sample_id``, which is what makes cross-technique correlation possible.
    """

    def __init__(self, mapping: dict[str, str] | None = None) -> None:
        self._mapping: dict[str, str] = dict(mapping or {})

    def __len__(self) -> int:
        return len(self._mapping)

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and key in self._mapping

    @property
    def mapping(self) -> dict[str, str]:
        return dict(self._mapping)

    def set(self, source: str, target: str) -> None:
        if not source or not target:
            raise ValueError("both sides of an identity mapping must be non-empty")
        self._mapping[source] = target

    def resolve(self, path: Path | str) -> str:
        """The sample id for a file: an explicit mapping, else the detected name.

        Both the full stem and the stripped base name are tried, so a user can
        map either ``FePtO-260-qmax30`` or ``FePtO-260``.
        """
        stem = _bare_stem(Path(path))
        if stem in self._mapping:
            return self._mapping[stem]
        base = base_sample_name(path)
        return self._mapping.get(base, base)


def parse_identity_mapping(text: str) -> SampleIdentityTable:
    """Parse the ``source=target`` block the GUI edits.

    Blank lines and ``#`` comments are ignored.  A line without ``=``, or with
    an empty side, is an error naming the line — students paste these by hand.
    """
    table = SampleIdentityTable()
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(f"Step {number} row missing '=': {raw!r}")
        source, _, target = line.partition("=")
        source, target = source.strip(), target.strip()
        if not source or not target:
            raise ValueError(f"Step {number} row '=' both sides must be nonempty: {raw!r}")
        table.set(source, target)
    return table
