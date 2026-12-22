#!/usr/bin/env python
"""Build the example Rietveld graphs in OriginPro.

Drives topas_multiphase_core.export_to_originpro with the example
neutron refinements. Everything lands in one
Origin project.

Run on Windows with a Python that has originpro, pandas, numpy, matplotlib
and a licensed OriginPro 2021+ installed.
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parent
if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

from topas_multiphase_core import (  # noqa: E402
    OriginProDataset,
    build_reflection_table,
    detect_axis_kind,
    export_to_originpro,
    load_profile,
    parse_inp_phases,
    parse_phase_hkl_declarations,
)

PROJECT = Path.cwd()
TOPAS_DIR = PROJECT / "ND" / "TOPAS"
OUT_DIR = PROJECT / "Report_V5"

RUNS = [(name, name + ".inp", name) for name in ("SampleA", "SampleB", "SampleC")]


def _template_candidates() -> list:
    """Graph templates to try, best first: this user's own, then Origin built-ins."""
    import os

    ranked: list = []
    user_files = Path(os.path.expanduser(r"~\Documents\OriginLab\User Files"))
    if user_files.exists():
        found = sorted(user_files.glob("*.otpu"))
        scored = []
        for path in found:
            stem = path.stem.lower()
            score = 9
            for i, keyword in enumerate(("refinement", "rietveld", "fitting", "ftting", "xrd")):
                if keyword in stem:
                    score = i
                    break
            scored.append((score, path))
        for _, path in sorted(scored, key=lambda t: t[0]):
            ranked.append(str(path))      # full path first
            ranked.append(path.stem)      # then the bare name
    ranked.extend(["line", "scatter", "Origin"])
    return ranked


def _install_template_fallback(op) -> None:
    """Make op.new_graph sweep a candidate list and report what actually worked."""
    original = op.new_graph
    candidates = _template_candidates()
    print("  graph template candidates:")
    for cand in candidates:
        print(f"    - {cand}")
    chosen: list = []

    def patched(lname=None, template=None, **kwargs):  # noqa: A002
        if chosen:
            try:
                graph = original(lname=lname, template=chosen[0], **kwargs)
                if graph is not None:
                    return graph
            except Exception:
                pass
        for cand in candidates:
            try:
                graph = original(lname=lname, template=cand, **kwargs)
            except Exception as exc:
                print(f"    [template] {cand!r} raised {type(exc).__name__}: {exc}")
                continue
            if graph is not None:
                if not chosen:
                    print(f"    [template] using {cand!r}")
                    chosen.append(cand)
                return graph
            print(f"    [template] {cand!r} returned None")
        try:
            graph = original(lname=lname, **kwargs)
            if graph is not None:
                print("    [template] using Origin's default (no template argument)")
                return graph
        except Exception as exc:
            print(f"    [template] default raised {type(exc).__name__}: {exc}")
        return None

    op.new_graph = patched


def build_dataset(sample: str, inp_name: str, prefix: str) -> OriginProDataset:
    inp = TOPAS_DIR / inp_name
    xy = TOPAS_DIR / f"{prefix}_X_Yobs.xy"
    fit = TOPAS_DIR / f"{prefix}_Yobs_Ycalc_Diff.txt"
    for path in (inp, xy, fit):
        if not path.exists():
            raise FileNotFoundError(path)

    profile = load_profile(xy, fit)
    phases = parse_inp_phases(inp)
    axis_kind = detect_axis_kind(inp, "ND")

    declared = parse_phase_hkl_declarations(inp)
    by_index = {d.phase_index: d.filename for d in declared.declarations}
    if declared.issues:
        for issue in declared.issues:
            print(f"  [warn] phase {issue.phase_index} {issue.phase_name}: {issue.code}")

    hkl_files: dict[str, Path] = {}
    for phase in phases:
        filename = by_index.get(phase.index) or phase.hkl_filename
        if not filename:
            print(f"  [warn] no hkl file declared for phase {phase.index} {phase.name}")
            continue
        path = TOPAS_DIR / filename
        if not path.exists():
            print(f"  [warn] declared hkl file missing: {path}")
            continue
        hkl_files[phase.name] = path

    reflections = build_reflection_table(phases, hkl_files, profile, axis_kind)
    print(
        f"  {sample}: axis={axis_kind}  profile rows={len(profile)}  "
        f"phases={[p.name for p in phases]}  reflections={len(reflections)}"
    )
    return OriginProDataset(
        sample_name=sample,
        profile=profile,
        reflections=reflections,
        axis_kind=axis_kind,
    )


def main() -> int:
    print("example -> OriginPro")
    print(f"  tool dir : {TOOL_DIR}")
    print(f"  data dir : {TOPAS_DIR}")
    print(f"  output   : {OUT_DIR}")
    print()

    try:
        import originpro as op
    except Exception as exc:
        print("[ERROR] the 'originpro' package is not importable in this Python.")
        print(f"        {exc}")
        print("        pip install originpro, and make sure OriginPro 2021+ is installed.")
        return 2

    # The tool hardcodes SXRD template names that only exist on another
    # machine. Wrap new_graph so it sweeps this user's own templates first and
    # still falls back to Origin's built-ins. new_graph returns None (it does
    # not raise) when a template cannot be resolved, which is why the tool's
    # own _try() helper reported nothing.
    _install_template_fallback(op)

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    datasets = []
    for sample, inp_name, prefix in RUNS:
        try:
            datasets.append(build_dataset(sample, inp_name, prefix))
        except Exception as exc:
            print(f"[ERROR] {sample}: {exc}")
            traceback.print_exc()
            return 3

    print()
    print("Launching OriginPro ...")
    try:
        opju = export_to_originpro(
            output_dir=OUT_DIR,
            base_name="Example",
            profile=datasets[0].profile,
            reflections=datasets[0].reflections,
            axis_kind=datasets[0].axis_kind,
            sample_name="Example",
            visible=True,
            datasets=datasets,
        )
    except Exception as exc:
        print(f"[ERROR] OriginPro automation failed: {exc}")
        traceback.print_exc()
        return 4

    print()
    print(f"[OK] Origin project written to: {opju}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
