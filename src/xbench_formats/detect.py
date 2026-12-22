"""Decide what a file is from its content, then from its extension and its folder name."""

from __future__ import annotations

import importlib
import re
from pathlib import Path

from xbench_core.errors import DataFormatError
from xbench_core.kinds import DataKind, kind_for_path, sniff_kind, spec_for
from xbench_core.signals import Signal, load_signal

from . import tables
from .base import NAME, SUFFIX, TITLES, FormatSpec, Head, Identification, Match
from .head import read_head
from .text import column_role, parse_table

MODULES = ("tables", "xrd", "xps", "jcamp", "optical", "nmr", "epr")
NAME_SUFFIXES = {".txt", ".csv", ".dat", ".asc", ".xy"}
OVERRIDES = (*tables.NAMED, "ignore")
_WORD = re.compile(
    r"(?<![a-z0-9])(xrd|uv[-_ ]?vis|xps|ftir|ir|ss[-_ ]?nmr|nmr|epr|esr|raman)(?![a-z0-9])"
)
_NAMED_KIND = {
    "xrd": "xy",
    "uvvis": "uvvis",
    "xps": "xps",
    "ftir": "ftir",
    "raman": "raman",
    "nmr": "nmr",
    "epr": "epr.cw",
    "table": "table",
}

Found = tuple[Match, FormatSpec]


def formats() -> list[FormatSpec]:
    specs: list[FormatSpec] = []
    for name in MODULES:
        specs += importlib.import_module(f"{__package__}.{name}").FORMATS
    return specs


def _family(match: Match, spec: FormatSpec) -> str:
    """Kinds of one technique do not compete with each other."""
    if match.kind in tables.TECHNIQUES:
        return tables.TECHNIQUES[match.kind]
    if match.kind in DataKind:
        technique = spec_for(match.kind).technique.value
        return "XRD" if technique == "ND" else technique
    return match.kind or spec.id


def _suffix_reader(kind: DataKind):
    def read(path: Path) -> list[Signal]:
        if spec_for(kind).technique.value == "Electrochemistry":
            from xbench_echem.io import load_chi_signal

            return [load_chi_signal(path)]
        return [load_signal(path)]

    return read


def _suffix_match(head: Head) -> Found | None:
    """What the extension, or a plugin's look at the header, already says."""
    kind = kind_for_path(head.path)
    reason = f"the file name or extension is that of a {kind} file" if kind else ""
    if kind is None:
        kind = sniff_kind(head.path)
        reason = f"its header is recognised as {kind}" if kind else ""
    if kind is None or (kind.value.startswith("epr.cw") and head.is_binary):
        return None
    spec = FormatSpec(
        f"suffix.{kind}", f"{kind} file", lambda _head: None, _suffix_reader(kind)
    )
    return Match(SUFFIX, reason, kind.value), spec


def _named(head: Head, relative: Path | str | None) -> list[Found]:
    """An untitled table takes the technique its folder or file name says."""
    if head.suffix not in NAME_SUFFIXES or head.is_binary:
        return []
    try:
        table = parse_table(head.text)
    except DataFormatError:
        return []
    if table.names or table.data.shape[1] not in (2, 3):
        return []
    parts = (
        Path(relative).parts
        if relative is not None
        else (head.path.parent.name, head.path.name)
    )
    found: dict[str, str] = {}
    for part in (*parts[:-1], Path(parts[-1]).stem):
        for word in _WORD.findall(part.lower()):
            plain = re.sub(r"[-_ ]", "", word)
            name = {"ir": "ftir", "ssnmr": "nmr", "esr": "epr"}.get(plain, plain)
            found.setdefault(name, word)
    return [
        (
            Match(NAME, f"the folder or file name says {word!r}", _NAMED_KIND[name]),
            tables.NAMED[name],
        )
        for name, word in found.items()
    ]


def _states_other_field_unit(head: Head) -> bool:
    try:
        table = parse_table(head.text)
    except DataFormatError:
        return False
    return any(
        column_role(n, u) == "magnetic_field"
        and (
            u.lower() in ("g", "gauss", "t")
            or re.search(r"(?<![a-z])(g|gauss)(?![a-z])", n.lower())
        )
        for n, u in zip(table.names, table.units, strict=False)
    )


def _is_plain(found: Found | None, head: Head) -> bool:
    if found is None:
        if head.is_binary:
            return False
        try:
            parse_table(head.text)
        except DataFormatError:
            return False
        return True
    match, spec = found
    plain = ("suffix.", "tables.table", "tables.titled.", "tables.named.")
    return not match.hint and spec.id.startswith(plain)


def _answer(path: Path, found: Found, warnings: tuple[str, ...] = ()) -> Identification:
    match, spec = found
    if spec.companion:
        status = "companion"
    elif match.hint or spec.read is None:
        status = "unreadable"
    else:
        status = "ok"
    return Identification(
        path, status, spec, match.kind, match.score, match.reason, match.hint, warnings
    )


def identify(
    path: Path | str, *, override: str | None = None, relative: Path | str | None = None
) -> Identification:
    path = Path(path)
    if override == "ignore":
        return Identification(path, "unknown", reason="set to ignore in file_types")
    head = read_head(path)
    found: list[Found] = []
    for spec in formats():
        try:
            match = spec.detect(head)
        except Exception:  # noqa: BLE001 - a detector that fails has not recognised the file
            continue
        if match is not None:
            found.append((match, spec))
    suffix = _suffix_match(head)
    if suffix is None or suffix[0].kind == "xy":
        named = _named(head, relative)
        if suffix is not None and [match.kind for match, _ in named] == ["xy"]:
            named = []  # an .xy file under "xrd" is read as before
        elif named:
            suffix = None  # an .xy file in a folder named after another test
        found += named
    if suffix is not None:
        found.append(suffix)
    found.sort(key=lambda item: -item[0].score)

    if override and override != "table" and override not in tables.NAMED:
        raise DataFormatError(
            f"file_types says {override!r}; use one of {', '.join(OVERRIDES)}."
        )
    if override and _is_plain(found[0] if found else None, head):
        kind = _NAMED_KIND[override]
        if suffix is not None and _family(*suffix) == tables.TECHNIQUES[kind]:
            return _answer(path, suffix)
        match = Match(TITLES, f"file_types in the settings says {override}", kind)
        return _answer(path, (match, tables.NAMED[override]))
    if not found:
        return Identification(path, "unknown", reason="its content matches no known format")

    best = found[0]
    rivals: dict[str, Found] = {}
    for match, spec in found:
        if best[0].score - match.score < 5:
            rivals.setdefault(_family(match, spec), (match, spec))
    if len(rivals) > 1:
        both = " and ".join(
            f"{family} ({match.reason})" for family, (match, _) in rivals.items()
        )
        return Identification(
            path,
            "ambiguous",
            score=best[0].score,
            reason=f"it could be {both}",
            hint="Say which it is with file_types in the settings.",
        )
    warnings: tuple[str, ...] = ()
    if suffix is not None and not best[0].hint and best[1] is not suffix[1]:
        same = _family(*best) == _family(*suffix)
        if (
            same
            and best[1].id.startswith("tables.titled.")
            and not (suffix[0].kind == "epr.cw" and _states_other_field_unit(head))
        ):
            warnings = (
                ("The x column says theta, not 2 theta; check that these are 2θ angles.",)
                if "theta" in _x_roles(head)
                else ()
            )
            best = suffix  # the same answer as before: read it as before
        elif not same:
            warnings = (
                f"The content looks like {best[1].label}, although the file name suggests "
                f"a {suffix[0].kind} file.",
            )
    return _answer(path, best, warnings)


def _x_roles(head: Head) -> list[str]:
    try:
        table = parse_table(head.text)
    except DataFormatError:
        return []
    return [column_role(n, u) for n, u in zip(table.names, table.units, strict=False)]


def load(path: Path | str, identification: Identification | None = None) -> list[Signal]:
    """Every curve in the file."""
    from .plugin import register

    register()
    found = identification or identify(path)
    if found.status != "ok":
        raise DataFormatError(found.hint or f"This file is not read because {found.reason}.")
    return found.format.read(Path(path))
