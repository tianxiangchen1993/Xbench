"""Processing steps and recipes: every operation named, versioned and replayable.

Idea from ASpecD / cwepr: processing is a list of named steps with
parameters.  Running a step appends a :class:`~xbench_core.signals.HistoryEntry`
to the result, so :meth:`Recipe.from_history` can rebuild the exact recipe from
any output, and :meth:`Recipe.run` can replay it on the raw file — the answer
to "how was this curve made?" is the curve itself.

A step is a function ``step(signal, **parameters) -> Signal`` registered with
:func:`register_step`.  It may instead return ``(signal, notes)``, where
``notes`` say what it could not carry through (``"σ not propagated"``); the
notes are stored in the history so nothing is lost silently.  Plugins register
their own steps the same way; the generic ones live in
:mod:`xbench_core.steps`.

Recipes save as JSON, or as YAML when PyYAML is installed.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import RecipeError
from .exporting import atomic_write
from .signals import HistoryEntry, Signal, load_signal

__all__ = [
    "StepSpec",
    "RecipeStep",
    "Recipe",
    "register_step",
    "registered_steps",
    "get_step",
    "apply_step",
]

StepFunction = Callable[..., "Signal | tuple[Signal, Sequence[str]]"]


@dataclass(frozen=True, slots=True)
class StepSpec:
    name: str
    version: str
    function: StepFunction
    description: str = ""

    def parameters(self) -> dict[str, Any]:
        """Parameter names and defaults (``inspect.Parameter.empty`` = required)."""
        signature = inspect.signature(self.function)
        return {
            name: param.default
            for name, param in list(signature.parameters.items())[1:]
        }


_STEPS: dict[str, StepSpec] = {}


def register_step(
    name: str, *, version: str = "1", description: str = ""
) -> Callable[[StepFunction], StepFunction]:
    """Decorator: make ``function`` available to recipes as ``name``.

    Bump ``version`` whenever the step's output for the same input and
    parameters changes; recipes recorded with the old version then refuse to
    replay instead of quietly producing different numbers.
    """
    if not name or any(ch.isspace() for ch in name):
        raise ValueError(f"step name {name!r} must be non-empty and contain no spaces")

    def decorator(function: StepFunction) -> StepFunction:
        existing = _STEPS.get(name)
        # The same function again (e.g. its module re-imported) just refreshes
        # the entry; a *different* function under the same name is refused.
        if existing is not None and _origin(existing.function) != _origin(function):
            raise ValueError(f"step {name!r} is already registered by {existing.function}")
        doc = description or (inspect.getdoc(function) or "").split("\n", 1)[0]
        _STEPS[name] = StepSpec(name=name, version=version, function=function, description=doc)
        return function

    return decorator


def _origin(function: StepFunction) -> tuple[str, str]:
    return function.__module__, function.__qualname__


def registered_steps() -> dict[str, StepSpec]:
    """All registered steps, by name."""
    return dict(_STEPS)


def get_step(name: str) -> StepSpec:
    try:
        return _STEPS[name]
    except KeyError:
        known = ", ".join(sorted(_STEPS)) or "(none)"
        raise RecipeError(
            f"unknown processing step {name!r}; registered steps: {known}"
        ) from None


def apply_step(signal: Signal, name: str, /, **parameters: Any) -> Signal:
    """Run one registered step and record it in the result's history."""
    spec = get_step(name)
    params = _json_safe(name, parameters)
    signature = inspect.signature(spec.function)
    takes_any = any(p.kind is p.VAR_KEYWORD for p in signature.parameters.values())
    unknown = sorted(set(params) - set(spec.parameters()))
    if unknown and not takes_any:
        # Named first: a typo in a hand-written recipe should be called a typo,
        # not reported as the correctly spelled parameter being "missing".
        raise RecipeError(
            f"step {name!r}: unknown parameter(s) {', '.join(unknown)}; "
            f"it takes: {', '.join(spec.parameters()) or '(none)'}"
        )
    try:
        signature.bind(signal, **params)
    except TypeError as exc:
        raise RecipeError(f"step {name!r}: {exc}") from None
    try:
        outcome = spec.function(signal, **params)
    except (ValueError, KeyError, IndexError) as exc:
        raise RecipeError(f"step {name!r} failed: {exc}") from exc
    result, notes = outcome if isinstance(outcome, tuple) else (outcome, ())
    if not isinstance(result, Signal):
        raise RecipeError(f"step {name!r} returned {type(result).__name__}, not a Signal")

    from . import __version__

    entry = HistoryEntry(
        step=name,
        version=spec.version,
        parameters=params,
        timestamp=HistoryEntry.now(),
        xbench_version=__version__,
        notes=tuple(str(note) for note in notes),
    )
    return result.with_history(entry)


@dataclass(frozen=True, slots=True)
class RecipeStep:
    step: str
    parameters: Mapping[str, Any] = field(default_factory=dict)
    #: The step version this was recorded with; ``None`` = whatever is installed.
    version: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"step": self.step, "parameters": dict(self.parameters)}
        if self.version is not None:
            data["version"] = self.version
        return data


@dataclass(frozen=True, slots=True)
class Recipe:
    """An ordered list of steps, plus a name and description for people."""

    steps: tuple[RecipeStep, ...] = ()
    name: str = ""
    description: str = ""

    def run(self, signal: Signal, *, strict: bool = True) -> Signal:
        """Apply every step in order.

        With ``strict`` (the default), a step recorded at a different version
        than the one installed is refused: the replay would not reproduce the
        original numbers, and saying so beats a plausible-looking wrong curve.
        """
        for index, step in enumerate(self.steps, start=1):
            spec = get_step(step.step)
            if strict and step.version is not None and step.version != spec.version:
                raise RecipeError(
                    f"step {index} ({step.step!r}) was recorded with version "
                    f"{step.version}, but version {spec.version} is installed; "
                    "results would differ (use strict=False to run anyway)"
                )
            signal = apply_step(signal, step.step, **dict(step.parameters))
        return signal

    def run_file(self, path: Path | str, *, strict: bool = True) -> Signal:
        """Read a data file and run the recipe on it."""
        return self.run(load_signal(path), strict=strict)

    @classmethod
    def from_history(cls, signal: Signal, *, name: str = "", description: str = "") -> Recipe:
        """The recipe that produced ``signal`` from its source, pinned to step versions."""
        return cls(
            steps=tuple(
                RecipeStep(entry.step, dict(entry.parameters), entry.version)
                for entry in signal.history
            ),
            name=name,
            description=description,
        )

    # ---- serialisation -----------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": "xbench-recipe/1",
            "name": self.name,
            "description": self.description,
            "steps": [step.to_dict() for step in self.steps],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Recipe:
        fmt = data.get("format", "xbench-recipe/1")
        if fmt != "xbench-recipe/1":
            raise RecipeError(f"unsupported recipe format {fmt!r}")
        steps = []
        for index, raw in enumerate(data.get("steps", ()), start=1):
            if isinstance(raw, str):
                raw = {"step": raw}
            if not isinstance(raw, Mapping) or "step" not in raw:
                raise RecipeError(f"recipe step {index} must name a 'step'")
            version = raw.get("version")
            steps.append(
                RecipeStep(
                    step=str(raw["step"]),
                    parameters=dict(raw.get("parameters") or {}),
                    version=None if version is None else str(version),
                )
            )
        return cls(
            steps=tuple(steps),
            name=str(data.get("name", "")),
            description=str(data.get("description", "")),
        )

    def save(self, path: Path | str) -> Path:
        """Write as ``.json``, or ``.yaml``/``.yml`` when PyYAML is available."""
        path = Path(path)
        suffix = path.suffix.lower()
        if suffix == ".json":
            text = json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n"
        elif suffix in (".yaml", ".yml"):
            text = _yaml().safe_dump(self.to_dict(), allow_unicode=True, sort_keys=False)
        else:
            raise RecipeError(f"recipe files must end in .json, .yaml or .yml, not {suffix!r}")
        return atomic_write(path, lambda temp: temp.write_text(text, encoding="utf-8"))

    @classmethod
    def load(cls, path: Path | str) -> Recipe:
        path = Path(path)
        text = path.read_text(encoding="utf-8")
        if path.suffix.lower() in (".yaml", ".yml"):
            data = _yaml().safe_load(text)
        else:
            data = json.loads(text)
        if not isinstance(data, Mapping):
            raise RecipeError(f"{path.name}: a recipe file must contain a mapping")
        return cls.from_dict(data)


def _json_safe(name: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    """Parameters exactly as they will be stored and replayed.

    Round-tripping through JSON here — not only at save time — means the run
    that happens now uses the same values a replay will (tuples become lists,
    NumPy scalars become floats), and anything unstorable fails immediately.
    """
    try:
        return json.loads(json.dumps(dict(parameters), default=_numpy_default))
    except TypeError as exc:
        raise RecipeError(
            f"step {name!r}: parameters must be JSON-serialisable ({exc})"
        ) from None


def _numpy_default(value: Any) -> Any:
    try:
        import numpy as np
    except ImportError:  # pragma: no cover - numpy is a core dependency
        raise TypeError(repr(value)) from None
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    raise TypeError(f"{type(value).__name__} is not JSON-serialisable")


def _yaml() -> Any:
    try:
        import yaml
    except ImportError:
        raise RecipeError(
            "YAML recipes need PyYAML (pip install pyyaml); save as .json instead"
        ) from None
    return yaml
