"""Finding and loading technique plugins.

A plugin is any installed package that declares an entry point in the
``xbench.plugins`` group, pointing at a callable that registers what the
plugin adds::

    # pyproject.toml of a hypothetical xbench-uvvis package
    [project.entry-points."xbench.plugins"]
    uvvis = "xbench_uvvis:register"

``register()`` uses the public registry functions —
:func:`~xbench_core.kinds.register_technique`,
:func:`~xbench_core.kinds.register_kind`,
:func:`~xbench_core.kinds.register_sniffer`,
:func:`~xbench_core.units.register_axis` — exactly as
:mod:`xbench_core.builtin_kinds` does for XAS, XRD and total scattering.

A plugin that fails to import or register is reported, never raised: one
broken package must not stop XBench from starting.
"""

from __future__ import annotations

import traceback
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points

__all__ = ["ENTRY_POINT_GROUP", "PluginResult", "load_plugins", "loaded_plugins"]

ENTRY_POINT_GROUP = "xbench.plugins"


@dataclass(frozen=True, slots=True)
class PluginResult:
    """What happened to one entry point."""

    name: str
    target: str            # "package.module:function"
    ok: bool
    error: str = ""        # one line for the UI
    detail: str = ""       # full traceback for the log

    def describe(self) -> str:
        if self.ok:
            return f"Plugin {self.name}: Loaded"
        return f"Plugin {self.name} Load failed: {self.error}"


_LOADED: dict[str, PluginResult] = {}


def load_plugins(
    group: str = ENTRY_POINT_GROUP,
    *,
    discovered: Iterable[EntryPoint] | None = None,
) -> list[PluginResult]:
    """Load every plugin in ``group`` once; return what happened to each.

    Safe to call more than once — a plugin already loaded successfully is not
    registered again.  ``discovered`` replaces entry-point discovery, for tests.
    """
    points = list(discovered) if discovered is not None else list(entry_points(group=group))
    results: list[PluginResult] = []
    for point in points:
        previous = _LOADED.get(point.name)
        if previous is not None and previous.ok:
            results.append(previous)
            continue
        result = _load_one(point)
        _LOADED[point.name] = result
        results.append(result)
    return results


def loaded_plugins() -> tuple[PluginResult, ...]:
    """Every plugin load attempted in this process, successful or not."""
    return tuple(_LOADED.values())


def _load_one(point: EntryPoint) -> PluginResult:
    try:
        target = point.load()
        if not callable(target):
            raise TypeError(f"{point.value} is not callable")
        register: Callable[[], object] = target
        register()
    except Exception as exc:  # noqa: BLE001 - reported, not raised; see module doc
        return PluginResult(
            name=point.name,
            target=point.value,
            ok=False,
            error=f"{type(exc).__name__}: {exc}",
            detail=traceback.format_exc(),
        )
    return PluginResult(name=point.name, target=point.value, ok=True)
