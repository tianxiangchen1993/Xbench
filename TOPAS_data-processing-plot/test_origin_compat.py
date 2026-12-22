"""Tests for the OriginPro compatibility layer.

None of these need OriginPro installed. They pin the behaviours that were
actually broken on a second machine, so a future edit cannot quietly
reintroduce them.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

import topas_origin_compat as compat


# ----------------------------------------------------------------- tick marks
def test_tick_segments_inserts_a_break_between_reflections():
    xs, ys = compat.tick_segments([1.0, 2.0], 0.0, 1.0)
    assert len(xs) == len(ys) == 6
    assert math.isnan(xs[2]) and math.isnan(ys[2])
    assert math.isnan(xs[5]) and math.isnan(ys[5])
    assert xs[0] == xs[1] == 1.0
    assert (ys[0], ys[1]) == (0.0, 1.0)


def test_tick_segments_empty_input():
    assert compat.tick_segments([], 0.0, 1.0) == ([], [])


def _reflections():
    return pd.DataFrame(
        {
            "phase_index": [1, 1, 2],
            "phase": ["NCM111", "NCM111", "Li2MnO3"],
            "plot_x": [1.0, 2.0, 1.5],
        }
    )


def test_add_tick_columns_names_columns_after_the_phase():
    frame = pd.DataFrame({"x": np.arange(20.0), "Yobs": np.zeros(20)})
    frame, specs = compat.add_tick_columns(frame, _reflections(), 0.0, 0.1, 0.2)
    assert [name for name, _, _ in specs] == ["NCM111", "Li2MnO3"]
    assert "NCM111" in frame.columns and "NCM111 x" in frame.columns
    # legend text must not be a placeholder like y_tick_1
    assert not any(col.startswith("y_tick") for col in frame.columns)


def test_add_tick_columns_does_not_truncate_long_reflection_lists():
    frame = pd.DataFrame({"x": np.arange(4.0), "Yobs": np.zeros(4)})
    many = pd.DataFrame(
        {
            "phase_index": [1] * 10,
            "phase": ["NCM111"] * 10,
            "plot_x": np.linspace(1.0, 2.0, 10),
        }
    )
    frame, specs = compat.add_tick_columns(frame, many, 0.0, 0.1, 0.2)
    assert len(frame) >= 30                      # 3 rows per reflection
    assert frame["NCM111"].notna().sum() == 20   # every reflection survived


def test_add_tick_columns_handles_empty_reflections():
    frame = pd.DataFrame({"x": [1.0]})
    out, specs = compat.add_tick_columns(frame, pd.DataFrame(), 0.0, 0.1, 0.2)
    assert specs == []
    assert out is frame


# ------------------------------------------------------------------ templates
def test_resolve_graph_templates_always_ends_with_builtins():
    templates = compat.resolve_graph_templates()
    assert templates[-len(compat.BUILTIN_GRAPH_TEMPLATES):] == list(
        compat.BUILTIN_GRAPH_TEMPLATES
    )


def test_resolve_graph_templates_ranks_user_templates_first(tmp_path, monkeypatch):
    monkeypatch.setenv("ORIGIN_USER_FILES", str(tmp_path))
    (tmp_path / "zzz-misc.otpu").write_text("x")
    (tmp_path / "XRD-refinement.otpu").write_text("x")
    templates = compat.resolve_graph_templates()
    stems = [t for t in templates if not t.endswith(".otpu")]
    assert stems[0] == "XRD-refinement"          # keyword ranked ahead of zzz-misc
    assert "zzz-misc" in stems
    assert templates[0].endswith("XRD-refinement.otpu")


def test_resolve_graph_templates_keeps_caller_hints_first():
    templates = compat.resolve_graph_templates(("SXRD-ftting",))
    assert templates[0] == "SXRD-ftting"


class _FakeOp:
    """Stands in for originpro. new_graph returns None for unknown templates,
    which is exactly how the real one reports failure."""

    def __init__(self, working: set[str]):
        self.working = working
        self.calls: list[str | None] = []

    def new_graph(self, lname=None, template=None, **kwargs):  # noqa: A002
        self.calls.append(template)
        if template in self.working:
            return f"graph:{template}"
        return None


def test_new_graph_fallback_reaches_a_builtin_when_no_template_resolves():
    op = _FakeOp({"line"})
    diag = compat.Diagnostics()
    restore = compat.install_new_graph_fallback(op, diag)
    assert op.new_graph(lname="g", template="SXRD-ftting") == "graph:line"
    assert diag  # the None returns were recorded, not swallowed
    restore()


def test_new_graph_fallback_caches_the_template_that_worked():
    op = _FakeOp({"line"})
    restore = compat.install_new_graph_fallback(op)
    op.new_graph(lname="a", template="SXRD-ftting")
    first = len(op.calls)
    op.new_graph(lname="b", template="SXRD-ftting")
    assert len(op.calls) == first + 1   # second graph resolved on the first try
    restore()


# ---------------------------------------------------------------- diagnostics
def test_diagnostics_records_none_returns_as_well_as_exceptions():
    diag = compat.Diagnostics()
    diag.attempt("silent", lambda: None)
    diag.attempt("loud", lambda: 1 / 0)
    assert len(diag) == 2
    assert "returned None" in diag.entries[0]
    assert "ZeroDivisionError" in diag.entries[1]


def test_diagnostics_write(tmp_path):
    diag = compat.Diagnostics()
    path = diag.write(tmp_path / "log.txt")
    assert "(none)" in path.read_text(encoding="utf-8")


# -------------------------------------------------------------------- LabTalk
class _FakeLayer:
    def __init__(self, reject: set[str]):
        self.reject = reject
        self.executed: list[str] = []

    def lt_exec(self, statement: str):
        if statement in self.reject:
            raise RuntimeError("unsupported property")
        self.executed.append(statement)


def test_lt_each_keeps_going_after_a_rejected_statement():
    layer = _FakeLayer({"bad;"})
    diag = compat.Diagnostics()
    ok = compat.lt_each(layer, ["good1;", "bad;", "good2;"], diag)
    assert ok == 2
    assert layer.executed == ["good1;", "good2;"]
    assert len(diag) == 1


def test_axis_titles_use_the_label_command_and_a_literal_angstrom():
    statements = compat.axis_title_statements(f"d-spacing ({compat.ANGSTROM})", "Intensity (a.u.)")
    assert statements[0].startswith("label -xb")
    assert statements[1].startswith("label -yl")
    assert "Å" in statements[0]
    assert "\\g(" not in statements[0]


def test_axis_range_statements_never_set_major_tick_counts_on_x():
    statements = compat.axis_range_statements(0.7, 2.55, 0.25, hide_y_scale=True)
    joined = " ".join(statements)
    assert "layer1.x.majorTicks" not in joined   # it is a COUNT, not a direction
    assert "layer1.x.inc = 0.25;" in statements
    assert "layer1.x.showAxes = 3;" in statements


# ------------------------------------------------------------------ licensing
def test_warn_if_demo_detects_evaluation_sessions():
    assert compat.warn_if_demo({"origin_version": "Origin 2022 (Demo)"})
    assert compat.warn_if_demo({"edition": "evaluation"})
    assert not compat.warn_if_demo({"origin_version": "9.9.0.225", "external_mode": True})


# ------------------------------------------------------------- python version
def test_check_python_version_passes_on_this_interpreter():
    assert compat.check_python_version() == ""
