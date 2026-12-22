from __future__ import annotations

import re
from pathlib import Path

from topas_report_model import OutPhase, OutResult, ParsedNumber

_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?"
_NUMBER_RE = re.compile(_NUMBER)
_VALUE_ESD_RE = re.compile(
    rf"(?P<value>{_NUMBER})(?:\s*`\s*_\s*(?P<esd>{_NUMBER}))?"
)
_PHASE_ALIASES = {
    "lmo": "Li2MnO3",
    "li2mno3": "Li2MnO3",
    "nmc": "LiNi0.33Co0.33Mn0.33O2",
    "ncm": "LiNi0.33Co0.33Mn0.33O2",
    "ncm111": "LiNi0.33Co0.33Mn0.33O2",
    "sp": "LiMn2O4",
    "limn2o4": "LiMn2O4",
}


def _active(line: str) -> bool:
    return not line.lstrip().startswith("'")


def parse_number(raw: str, line_number: int | None = None) -> ParsedNumber:
    match = _VALUE_ESD_RE.search(raw)
    if not match:
        return ParsedNumber(None, raw=raw.strip(), line_number=line_number)
    return ParsedNumber(
        value=float(match.group("value")),
        esd=float(match.group("esd")) if match.group("esd") else None,
        raw=raw.strip(),
        line_number=line_number,
    )


def _first_number_after(line: str, key: str, line_number: int) -> ParsedNumber:
    match = re.search(rf"^\s*{re.escape(key)}\b(.*)$", line, re.IGNORECASE)
    if not match:
        return ParsedNumber(None, line_number=line_number)
    tail = match.group(1)
    number = _VALUE_ESD_RE.search(tail)
    return parse_number(number.group(0), line_number) if number else ParsedNumber(None)


def _phase_weight_alias(name: str) -> str | None:
    lowered = re.sub(r"[^a-z0-9]", "", name.casefold())
    return _PHASE_ALIASES.get(lowered)


def _parse_phase(lines: list[str], start: int, end: int) -> OutPhase:
    name = ""
    space_group = ""
    phase_line = start + 1
    lattice: dict[str, ParsedNumber] = {}
    for index in range(start, end):
        line = lines[index]
        if not _active(line):
            continue
        name_match = re.search(r'\bphase_name\s+"([^"]+)"', line, re.IGNORECASE)
        if name_match:
            name = name_match.group(1).strip()
            phase_line = index + 1
        sg_match = re.search(r'\bspace_group\s+"([^"]+)"', line, re.IGNORECASE)
        if sg_match:
            space_group = sg_match.group(1).strip()
        for key in ("a", "b", "c", "al", "be", "ga"):
            match = re.match(rf"^\s*{key}\b(.*)$", line, re.IGNORECASE)
            if not match or key in lattice:
                continue
            tail = re.split(r"\s+(?:min|max)\b|_LIMIT_", match.group(1), maxsplit=1, flags=re.IGNORECASE)[0].strip()
            tokens = tail.split()
            if tokens and tokens[0] == "@":
                tail = " ".join(tokens[1:])
            elif len(tokens) > 1 and re.search(r"[A-Za-z_]", tokens[0]):
                # TOPAS aliases such as nmc_a and Cubic1 precede the value.
                tail = " ".join(tokens[1:])
            number = _VALUE_ESD_RE.search(tail)
            if number:
                lattice[key] = parse_number(number.group(0), index + 1)

    return OutPhase(
        name=name or f"Phase_{phase_line}",
        space_group=space_group,
        lattice=lattice,
        source_line=phase_line,
    )


def _parse_phase_metrics(lines: list[str], start: int, end: int) -> OutPhase:
    phase = _parse_phase(lines, start, end)
    scale = ParsedNumber(None)
    r_bragg = ParsedNumber(None)
    phase_mac = ParsedNumber(None)
    volume = ParsedNumber(None)
    weight = ParsedNumber(None)
    mvw: list[ParsedNumber] = []
    for index in range(start, end):
        line = lines[index]
        if not _active(line):
            continue
        for key, target in (
            ("scale", "scale"),
            ("r_bragg", "r_bragg"),
            ("phase_MAC", "phase_mac"),
            ("volume", "volume"),
        ):
            if re.match(rf"^\s*{re.escape(key)}\b", line, re.IGNORECASE):
                value = _first_number_after(line, key, index + 1)
                if target == "scale":
                    scale = value
                elif target == "r_bragg":
                    r_bragg = value
                elif target == "phase_mac":
                    phase_mac = value
                else:
                    volume = value
        mvw_match = re.search(r"\bMVW\s*\(([^)]*)\)", line, re.IGNORECASE)
        if mvw_match:
            mvw = [parse_number(part, index + 1) for part in mvw_match.group(1).split(",")]
            if len(mvw) >= 3:
                weight = mvw[2]
    return OutPhase(
        name=phase.name,
        space_group=phase.space_group,
        scale=scale,
        r_bragg=r_bragg,
        phase_mac=phase_mac,
        weight_percent=weight,
        lattice=phase.lattice,
        volume=volume,
        source_line=phase.source_line,
    )


def parse_out(path: str | Path) -> OutResult:
    source = Path(path)
    lines = source.read_text(encoding="utf-8", errors="replace").splitlines()
    global_line = next(
        (line for line in lines if _active(line) and re.search(r"\br_wp\b", line, re.IGNORECASE)),
        "",
    )

    def global_metric(name: str) -> ParsedNumber:
        match = re.search(rf"\b{re.escape(name)}\s+({_NUMBER}(?:\s*`\s*_\s*{_NUMBER})?)", global_line, re.IGNORECASE)
        return parse_number(match.group(1), lines.index(global_line) + 1) if match else ParsedNumber(None)

    starts = [
        index
        for index, line in enumerate(lines)
        if _active(line) and re.fullmatch(r"\s*str\s*", line, re.IGNORECASE)
    ]
    phases = tuple(
        _parse_phase_metrics(lines, start, starts[pos + 1] if pos + 1 < len(starts) else len(lines))
        for pos, start in enumerate(starts)
    )
    qpa: dict[str, ParsedNumber] = {}
    for index, line in enumerate(lines):
        if not _active(line):
            continue
        match = re.search(
            rf"\bqpa_w_([A-Za-z0-9_]+)\s+({_NUMBER})", line, re.IGNORECASE
        )
        if match:
            qpa[_phase_weight_alias(match.group(1)) or match.group(1)] = parse_number(match.group(2), index + 1)
    return OutResult(
        path=source,
        r_wp=global_metric("r_wp"),
        r_exp=global_metric("r_exp"),
        r_p=global_metric("r_p"),
        gof=global_metric("gof"),
        weighted_durbin_watson=global_metric("weighted_Durbin_Watson"),
        phases=phases,
        qpa_weights=qpa,
    )
