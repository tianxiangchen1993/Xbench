from __future__ import annotations

import re
from pathlib import Path

from topas_report_model import CifResult

_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?"


def _clean(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] in "'\"" and value[-1] == value[0]:
        return value[1:-1]
    return value


def _number(value: str) -> float | None:
    match = re.search(_NUMBER, value)
    return float(match.group(0)) if match else None


def parse_cif(path: str | Path) -> CifResult:
    source = Path(path)
    lines = source.read_text(encoding="utf-8", errors="replace").splitlines()
    fields: dict[str, str] = {}
    data_name = ""
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.casefold().startswith("data_"):
            data_name = stripped[5:].strip()
            continue
        match = re.match(r"^(_\S+)\s+(.*)$", stripped)
        if match:
            fields[match.group(1)] = _clean(match.group(2).strip())

    cell = {
        key.removeprefix("_cell_"): value
        for key, raw in fields.items()
        if key.startswith("_cell_") and (value := _number(raw)) is not None
    }
    source_out = fields.get("_topas_source_out", "")
    return CifResult(
        path=source,
        data_name=data_name,
        phase_name=fields.get("_chemical_name_mineral", "") or data_name,
        space_group=(
            fields.get("_space_group_name_H-M_alt")
            or fields.get("_symmetry_space_group_name_H-M")
            or fields.get("_symmetry_space_group_name_H-M_alt", "")
        ),
        space_group_number=(
            int(_number(fields["_space_group_IT_number"]))
            if fields.get("_space_group_IT_number") and _number(fields["_space_group_IT_number"]) is not None
            else None
        ),
        cell=cell,
        r_wp=_number(fields.get("_pd_proc_ls_prof_wR_factor", "")),
        weight_percent=_number(fields.get("_topas_phase_weight_percent", "")),
        source_out=source_out,
    )
