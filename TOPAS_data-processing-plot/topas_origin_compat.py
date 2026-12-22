"""Compatibility layer for the OriginPro export path.

Everything in here exists because the original export code made assumptions
that only held on the machine it was written on, or because it used an
OriginPro / LabTalk idiom that behaves differently from what it looks like.
Each helper documents the concrete failure it fixes.

The module never imports originpro itself. Callers pass the already-imported
module in, so this file stays importable on machines without OriginPro and
stays unit-testable without Origin installed.

See COMPATIBILITY.md and DECISION_002_origin_export_compatibility.md.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

import numpy as np
import pandas as pd

ANGSTROM = "\u00c5"

# Graph templates shipped with Origin. Tried after the user's own templates so
# that a graph is always produced even when no custom template resolves.
BUILTIN_GRAPH_TEMPLATES: tuple[str, ...] = ("line", "scatter", "Origin")

# Ranked keywords used to pick the most relevant user template first.
TEMPLATE_KEYWORDS: tuple[str, ...] = (
    "refinement",
    "rietveld",
    "fitting",
    "ftting",
    "sxrd",
    "xrd",
)


# ----------------------------------------------------------------- diagnostics
@dataclass
class Diagnostics:
    """Collects non-fatal failures so they can be reported instead of vanishing."""

    entries: list[str] = field(default_factory=list)

    def record(self, label: str, exc: BaseException | None = None, note: str = "") -> None:
        if exc is not None:
            self.entries.append(f"{label}: {type(exc).__name__}: {exc}")
        else:
            self.entries.append(f"{label}: {note}")

    def attempt(self, label: str, func: Callable[[], Any]) -> Any:
        """Run func, recording any exception. Returns None on failure.

        Unlike a bare try/except this also records a None *return*, because
        several originpro calls report failure by returning None rather than
        raising. op.new_graph is the important one: a template it cannot
        resolve produces None silently, so the original code's _try helper
        reported nothing at all while every graph attempt failed.
        """
        try:
            result = func()
        except Exception as exc:  # noqa: BLE001
            self.record(label, exc)
            return None
        if result is None:
            self.record(label, note="returned None")
        return result

    def write(self, path: str | Path) -> Path:
        target = Path(path)
        body = "\n".join(self.entries) if self.entries else "(none)"
        target.write_text(
            "OriginPro export diagnostics\n" + "=" * 50 + "\n" + body + "\n",
            encoding="utf-8",
        )
        return target

    def __bool__(self) -> bool:
        return bool(self.entries)

    def __len__(self) -> int:
        return len(self.entries)


# ------------------------------------------------------------------- templates
def origin_user_files_dir() -> Path:
    """Best guess at this user's Origin User Files folder.

    ORIGIN_USER_FILES overrides the default location for this account.
    """
    env = os.environ.get("ORIGIN_USER_FILES")
    if env:
        return Path(env)
    return Path(os.path.expanduser(r"~\Documents\OriginLab\User Files"))


def resolve_graph_templates(extra: Sequence[str] = ()) -> list[str]:
    """Ranked graph-template candidates: caller's, this user's, then built-ins.

    Returns full paths *and* bare stems for user templates, because different
    originpro versions accept one or the other.
    """
    ranked: list[str] = [str(item) for item in extra if item]

    user_dir = origin_user_files_dir()
    if user_dir.is_dir():
        scored: list[tuple[int, Path]] = []
        for path in sorted(user_dir.glob("*.otpu")):
            stem = path.stem.lower()
            score = len(TEMPLATE_KEYWORDS)
            for rank, keyword in enumerate(TEMPLATE_KEYWORDS):
                if keyword in stem:
                    score = rank
                    break
            scored.append((score, path))
        for _, path in sorted(scored, key=lambda item: (item[0], item[1].name)):
            ranked.append(str(path))
            ranked.append(path.stem)

    ranked.extend(BUILTIN_GRAPH_TEMPLATES)

    seen: set[str] = set()
    unique: list[str] = []
    for item in ranked:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def install_new_graph_fallback(op, diagnostics: Diagnostics | None = None) -> Callable[[], None]:
    """Wrap op.new_graph so a missing template degrades instead of failing.

    op.new_graph returns None for an unresolvable template rather than raising,
    so a caller that only guards against exceptions sees nothing wrong while
    every attempt fails. This wrapper sweeps the ranked candidate list, caches
    the first template that actually produces a graph, and finally tries
    new_graph with no template at all.

    Returns a callable that restores the original function.
    """
    # NOTE: not `diagnostics or Diagnostics()`. Diagnostics defines __bool__,
    # so an empty collector passed by the caller is falsy and would be silently
    # replaced, sending every recorded failure to a throwaway object.
    diag = Diagnostics() if diagnostics is None else diagnostics
    original = op.new_graph
    candidates = resolve_graph_templates()
    chosen: list[str] = []

    def patched(lname=None, template=None, **kwargs):  # noqa: A002
        order: list[str] = []
        if chosen:
            order.append(chosen[0])
        if template and str(template) not in order:
            order.append(str(template))
        order.extend(item for item in candidates if item not in order)

        for candidate in order:
            try:
                graph = original(lname=lname, template=candidate, **kwargs)
            except Exception as exc:  # noqa: BLE001
                diag.record(f"new_graph template {candidate!r}", exc)
                continue
            if graph is not None:
                if not chosen:
                    chosen.append(candidate)
                return graph
            diag.record(f"new_graph template {candidate!r}", note="returned None")

        try:
            graph = original(lname=lname, **kwargs)
        except Exception as exc:  # noqa: BLE001
            diag.record("new_graph without template", exc)
            return None
        if graph is None:
            diag.record("new_graph without template", note="returned None")
        return graph

    op.new_graph = patched

    def restore() -> None:
        op.new_graph = original

    return restore


# ----------------------------------------------------------------- tick marks
def tick_segments(
    positions: Iterable[float], y_bottom: float, y_top: float
) -> tuple[list[float], list[float]]:
    """Vertical Bragg ticks as separate strokes.

    Two points per reflection joined by a line plot connects the top of one
    tick to the bottom of the next, which renders as a sawtooth. Emitting a
    third row of NaN breaks the polyline so each reflection draws on its own.
    """
    xs: list[float] = []
    ys: list[float] = []
    for position in positions:
        value = float(position)
        xs.extend([value, value, np.nan])
        ys.extend([y_bottom, y_top, np.nan])
    return xs, ys


def add_tick_columns(
    frame: pd.DataFrame,
    reflections: pd.DataFrame,
    y_base: float,
    tick_height: float,
    row_gap: float,
) -> tuple[pd.DataFrame, list[tuple[str, str, str]]]:
    """Return (frame, specs) with per-phase tick columns appended.

    Columns are named after the phase so Origin's legend shows the phase name
    instead of a placeholder such as y_tick_1. The frame is extended when the
    tick series is longer than the profile, instead of silently truncating the
    reflection list to the number of profile rows.

    specs is [(phase_name, x_column, y_column), ...]. The frame is returned
    because padding may replace it with a longer copy.
    """
    specs: list[tuple[str, str, str]] = []
    if reflections is None or reflections.empty or "plot_x" not in reflections.columns:
        return frame, specs

    phase_names = (
        reflections.sort_values("phase_index")["phase"].dropna().drop_duplicates().tolist()
    )
    for phase_index, phase_name in enumerate(phase_names):
        rows = reflections.loc[reflections["phase"] == phase_name]
        positions = rows["plot_x"].dropna().to_numpy(dtype=float)
        if positions.size == 0:
            continue
        bottom = y_base - phase_index * row_gap
        xs, ys = tick_segments(positions, bottom, bottom + tick_height)

        if len(xs) > len(frame):
            pad = len(xs) - len(frame)
            frame = pd.concat(
                [frame, pd.DataFrame(index=range(pad), columns=frame.columns)],
                ignore_index=True,
            )

        x_col = f"{phase_name} x"
        y_col = str(phase_name)
        frame[x_col] = np.nan
        frame[y_col] = np.nan
        frame.loc[: len(xs) - 1, x_col] = xs
        frame.loc[: len(ys) - 1, y_col] = ys
        specs.append((phase_name, x_col, y_col))
    return frame, specs


# --------------------------------------------------------------- LabTalk exec
def lt_each(
    target,
    statements: Sequence[str],
    diagnostics: Diagnostics | None = None,
    label: str = "labtalk",
) -> int:
    """Execute LabTalk statements one at a time.

    A multi-statement string passed to lt_exec stops at the first statement
    Origin rejects, and every statement after it is silently skipped. Sending
    them individually means one unsupported property costs one setting rather
    than the whole block, and the diagnostics name the offending statement.

    Returns the number of statements that executed without error.
    """
    # NOTE: not `diagnostics or Diagnostics()`. Diagnostics defines __bool__,
    # so an empty collector passed by the caller is falsy and would be silently
    # replaced, sending every recorded failure to a throwaway object.
    diag = Diagnostics() if diagnostics is None else diagnostics
    ok = 0
    for statement in statements:
        text = statement.strip()
        if not text:
            continue
        try:
            target.lt_exec(text)
            ok += 1
        except Exception as exc:  # noqa: BLE001
            diag.record(f"{label}: {text}", exc)
    return ok


def axis_title_statements(x_title: str, y_title: str) -> list[str]:
    """Axis titles via the label command.

    Setting layerN.x.label.text$ is rejected on some builds, and Origin
    otherwise derives the Y title from the first Y column's long name, which is
    why an untouched graph ends up titled 'Obs.'. The label command works on
    every version tested. The Angstrom sign is passed as a literal character:
    the \\g(\\c5A) escape does not resolve in Origin 2022.
    """
    return [f"label -xb {x_title};", f"label -yl {y_title};"]


# NOTE ON TICK PROPERTIES
# layer.x.majorTicks is the NUMBER of major ticks, not the tick direction.
# Setting it to 1 leaves a single labelled tick on the whole axis. Use inc for
# spacing and leave the direction alone unless a theme is being applied.
def axis_range_statements(
    x_from: float, x_to: float, x_inc: float | None = None,
    y_from: float | None = None, y_to: float | None = None,
    hide_y_scale: bool = False,
) -> list[str]:
    statements = [f"layer1.x.from = {x_from};", f"layer1.x.to = {x_to};"]
    if x_inc:
        statements.append(f"layer1.x.inc = {x_inc};")
    if y_from is not None:
        statements.append(f"layer1.y.from = {y_from};")
    if y_to is not None:
        statements.append(f"layer1.y.to = {y_to};")
    if hide_y_scale:
        statements.extend([
            "layer1.y.majorTicks = 0;",
            "layer1.y.minorTicks = 0;",
            "layer1.y.showLabels = 0;",
        ])
    statements.extend(["layer1.x.showAxes = 3;", "layer1.y.showAxes = 3;"])
    return statements


# ------------------------------------------------------------------- licensing
def license_state(op, diagnostics: Diagnostics | None = None) -> dict:
    """Report what kind of Origin session originpro is actually driving.

    An unlicensed COM-launched instance runs in demo mode and stamps every
    exported figure with a 'demo' watermark without raising anything, so this
    has to be checked explicitly before a batch of exports is trusted.
    """
    # NOTE: not `diagnostics or Diagnostics()`. Diagnostics defines __bool__,
    # so an empty collector passed by the caller is falsy and would be silently
    # replaced, sending every recorded failure to a throwaway object.
    diag = Diagnostics() if diagnostics is None else diagnostics
    info: dict = {
        "originpro_version": getattr(op, "__version__", "unknown"),
        "external_mode": getattr(op, "oext", None),
    }
    for key, expr in (
        ("origin_version", "$(@V)"),
        ("origin_edition", "%(@VER$)"),
    ):
        try:
            info[key] = op.lt_str(expr)
        except Exception as exc:  # noqa: BLE001
            diag.record(f"license probe {key}", exc)
            info[key] = "unavailable"
    return info


def warn_if_demo(info: dict) -> str:
    """Return a human-readable warning when the session looks unlicensed."""
    blob = " ".join(str(value).lower() for value in info.values())
    if "demo" in blob or "eval" in blob or "viewer" in blob:
        return (
            "Origin appears to be running in demo or evaluation mode. Exported "
            "graphs will carry a 'demo' watermark. Start a licensed Origin "
            "session manually before running the export so that originpro "
            "attaches to it instead of launching its own instance."
        )
    return ""


# ------------------------------------------------------------- python version
MINIMUM_PYTHON = (3, 10)
MINIMUM_PYTHON_REASON = (
    "topas_multiphase_core uses @dataclass(slots=True), which was added in "
    "Python 3.10. On an older interpreter the module fails to import with "
    "TypeError: dataclass() got an unexpected keyword argument 'slots'."
)


def check_python_version() -> str:
    import sys

    if sys.version_info < MINIMUM_PYTHON:
        return (
            f"Python {sys.version.split()[0]} is too old. "
            f"This package needs {MINIMUM_PYTHON[0]}.{MINIMUM_PYTHON[1]} or newer. "
            + MINIMUM_PYTHON_REASON
        )
    return ""
