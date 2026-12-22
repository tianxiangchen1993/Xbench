"""Per-workbench session memory (standard §8): ``%LOCALAPPDATA%\\XBench\\workbench.toml``.

Deliberately not the repo's own config — cloud storage syncs this project across
machines, and a file with another machine's absolute paths in it is worse than
no memory at all.  One file, one ``[<workbench key>]`` table per window, so
the three workbenches' settings coexist without one save clobbering another.

Values are always scalars or lists of scalars (paths as strings, floats,
bools) — nothing here ever needs nested tables, so a few-line hand-written
writer is enough and avoids a dependency the base install doesn't otherwise
need (reading uses the standard library's ``tomllib``).
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

__all__ = ["default_base_dir", "load_workbench", "save_workbench"]


def default_base_dir() -> Path:
    """``%LOCALAPPDATA%\\XBench``, falling back to a sane path off Windows."""
    local = os.environ.get("LOCALAPPDATA")
    root = Path(local) if local else Path.home() / "AppData" / "Local"
    return root / "XBench"


def _config_path(base_dir: Path) -> Path:
    return base_dir / "workbench.toml"


def _read_all(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
        # A corrupt or half-written file must not brick every workbench's
        # memory — it just means this launch starts with nothing remembered.
        return {}
    return {key: value for key, value in raw.items() if isinstance(value, dict)}


def load_workbench(key: str, *, base_dir: Path | None = None) -> dict[str, Any]:
    """This workbench's remembered settings, or ``{}`` if there are none yet."""
    path = _config_path(base_dir or default_base_dir())
    return dict(_read_all(path).get(key, {}))


def save_workbench(key: str, values: dict[str, Any], *, base_dir: Path | None = None) -> None:
    """Persist ``values`` under ``[key]``, leaving every other section intact."""
    base = base_dir or default_base_dir()
    path = _config_path(base)
    base.mkdir(parents=True, exist_ok=True)

    everything = _read_all(path)
    everything[key] = dict(values)
    text = _dump(everything)

    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)  # atomic on Windows and POSIX alike


def _dump(sections: dict[str, dict[str, Any]]) -> str:
    lines: list[str] = []
    for section in sorted(sections):
        lines.append(f"[{section}]")
        for field_key, value in sections[section].items():
            lines.append(f"{field_key} = {_dump_value(value)}")
        lines.append("")
    return "\n".join(lines)


def _dump_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    if isinstance(value, list | tuple):
        return "[" + ", ".join(_dump_value(item) for item in value) + "]"
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
