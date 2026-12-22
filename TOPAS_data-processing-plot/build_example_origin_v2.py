"""Build the example Rietveld graphs in OriginPro, properly formatted.

Data extraction still goes through topas_multiphase_core. Only the
Origin plotting layer is rewritten, because the tool draws the two hkl tick rows
as a single connected line, which comes out as a sawtooth instead of tick marks.

Run inside the topas_gui env:
    python build_example_origin_v2.py
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

import numpy as np

TOOL_DIR = Path(__file__).resolve().parent
if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

from topas_multiphase_core import (  # noqa: E402
    build_reflection_table,
    detect_axis_kind,
    load_profile,
    parse_inp_phases,
    parse_phase_hkl_declarations,
)

PROJECT = Path.cwd()
TOPAS_DIR = PROJECT / "ND" / "TOPAS"
OUT_DIR = PROJECT / "Report_V5"
PREVIEW_DIR = TOOL_DIR

RUNS = [(name, name + ".inp", name) for name in ("SampleA", "SampleB", "SampleC")]

C_OBS = "#D9948E"
C_CAL = "#1F3B70"
C_DIF = "#A9A9A9"
C_TK1 = "#1F3B70"
C_TK2 = "#6FBE44"

FIT_MIN, FIT_MAX = 0.70, 2.55


def rgb(hex_color: str) -> int:
    """Origin colour integer, BGR packed."""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return r + (g << 8) + (b << 16)


WARNINGS: list = []


def try_(label, func):
    try:
        return func()
    except Exception as exc:  # noqa: BLE001
        msg = f"{label}: {type(exc).__name__}: {exc}"
        WARNINGS.append(msg)
        print(f"    [warn] {msg}")
        return None


def tick_segments(xs, y0, y1):
    """Three rows per reflection: bottom, top, gap. A line plot then draws
    separate vertical strokes instead of one connected zigzag."""
    xa, ya = [], []
    for x in xs:
        xa.extend([x, x, np.nan])
        ya.extend([y0, y1, np.nan])
    return xa, ya


def extract(sample, inp_name, prefix):
    inp = TOPAS_DIR / inp_name
    profile = load_profile(TOPAS_DIR / f"{prefix}_X_Yobs.xy",
                           TOPAS_DIR / f"{prefix}_Yobs_Ycalc_Diff.txt")
    phases = parse_inp_phases(inp)
    axis_kind = detect_axis_kind(inp, "ND")
    decl = parse_phase_hkl_declarations(inp)
    by_index = {d.phase_index: d.filename for d in decl.declarations}
    hkl_files = {}
    for phase in phases:
        fn = by_index.get(phase.index) or phase.hkl_filename
        if fn and (TOPAS_DIR / fn).exists():
            hkl_files[phase.name] = TOPAS_DIR / fn
    refl = build_reflection_table(phases, hkl_files, profile, axis_kind)
    return profile, refl, [p.name for p in phases]


def main() -> int:
    try:
        import originpro as op
    except Exception as exc:
        print(f"[ERROR] originpro not importable: {exc}")
        return 2

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    op.set_show(True)
    import topas_origin_compat as compat
    diag = compat.Diagnostics()
    info = compat.license_state(op, diag)
    for probe, expr in (
        ("@V", "$(@V)"), ("VER$", "%(@VER$)"), ("@OV", "$(@OV)"),
        ("PROG$", "%(PROG$)"), ("@LIC", "$(@LIC)"), ("SYSTEM.EVAL", "$(system.eval)"),
        ("@DEMO", "$(@DEMO)"), ("EXEPATH$", "%(@A)"),
    ):
        try:
            info[probe] = op.lt_str(expr)
        except Exception as exc:
            info[probe] = f"<{type(exc).__name__}: {exc}>"
    WARNINGS.append("--- Origin session ---")
    for key, value in info.items():
        line = f"{key} = {value}"
        print(f"  {line}")
        WARNINGS.append(line)
    note = compat.warn_if_demo(info)
    if note:
        print(f"  [LICENCE] {note}")
        WARNINGS.append(f"LICENCE: {note}")
    WARNINGS.append("--- LabTalk failures ---")
    op.new()

    opju = OUT_DIR / "Example_Rietveld.opju"

    try:
        for sample, inp_name, prefix in RUNS:
            from topas_out_parser import parse_out
            results = (TOPAS_DIR / inp_name).with_suffix(".out")
            rwp = parse_out(results).r_wp.value if results.is_file() else None
            caption = sample if rwp is None else f"{sample}  Rwp = {rwp:.3f}%"
            print(f"\n{sample}")
            profile, refl, phase_names = extract(sample, inp_name, prefix)

            d = profile["x"].to_numpy(float)
            yobs = profile["Yobs"].to_numpy(float)
            ycal = profile["Ycalc"].to_numpy(float)
            ydif = profile["Ydiff"].to_numpy(float)

            base = float(np.percentile(yobs, 2))
            span = float(yobs.max() - base)
            diff_plot = ydif + (base - 0.185 * span)
            t1_lo, t1_hi = base - 0.320 * span, base - 0.320 * span + 0.052 * span
            t2_lo, t2_hi = base - 0.395 * span, base - 0.395 * span + 0.052 * span

            p1, p2 = phase_names[0], phase_names[1] if len(phase_names) > 1 else ""
            x1 = refl.loc[refl["phase"] == p1, "plot_x"].to_numpy(float)
            x2 = refl.loc[refl["phase"] == p2, "plot_x"].to_numpy(float) if p2 else np.array([])
            t1x, t1y = tick_segments(x1, t1_lo, t1_hi)
            t2x, t2y = tick_segments(x2, t2_lo, t2_hi)
            print(f"  ticks: NCM111={len(x1)}  Li2MnO3={len(x2)}")

            wks = op.new_sheet("w", lname=f"{sample}_data")
            wks.cols = 8
            wks.from_list(0, d.tolist(), "d-spacing", "A")
            wks.from_list(1, yobs.tolist(), "Obs.")
            wks.from_list(2, ycal.tolist(), "Cal.")
            wks.from_list(3, diff_plot.tolist(), "Diff.")
            wks.from_list(4, t1x, "NCM111 x")
            wks.from_list(5, t1y, "NCM111")
            wks.from_list(6, t2x, "Li2MnO3 x")
            wks.from_list(7, t2y, "Li2MnO3")
            try_("set column axis types", lambda: wks.cols_axis("xyyyxyxy"))

            gp = op.new_graph(lname=f"{sample}_Rietveld", template="line")
            if gp is None:
                gp = op.new_graph(lname=f"{sample}_Rietveld")
            gl = gp[0]

            p_obs = gl.add_plot(wks, coly=1, colx=0, type=201)
            p_cal = gl.add_plot(wks, coly=2, colx=0, type=200)
            p_dif = gl.add_plot(wks, coly=3, colx=0, type=200)
            p_t1 = gl.add_plot(wks, coly=5, colx=4, type=200)
            p_t2 = gl.add_plot(wks, coly=7, colx=6, type=200)

            try_("obs symbol shape", lambda: setattr(p_obs, "symbol_kind", 2))
            try_("obs symbol size", lambda: setattr(p_obs, "symbol_size", 3))
            try_("obs colour", lambda: setattr(p_obs, "color", C_OBS))
            try_("obs solid fill", lambda: op.lt_exec(
                f"set {wks.lt_range()}!col(2) -kf 1; set {wks.lt_range()}!col(2) -cf {rgb(C_OBS)};"))
            try_("cal colour", lambda: setattr(p_cal, "color", C_CAL))
            try_("cal width", lambda: setattr(p_cal, "line_width", 1.0))
            try_("diff colour", lambda: setattr(p_dif, "color", C_DIF))
            try_("diff width", lambda: setattr(p_dif, "line_width", 0.8))
            try_("tick1 colour", lambda: setattr(p_t1, "color", C_TK1))
            try_("tick1 width", lambda: setattr(p_t1, "line_width", 0.8))
            try_("tick2 colour", lambda: setattr(p_t2, "color", C_TK2))
            try_("tick2 width", lambda: setattr(p_t2, "line_width", 0.8))

            # One LabTalk statement per call. A single bad statement inside a
            # multi-line lt_exec silently kills every statement after it, which
            # is what left the Y title and the frame unset last time.
            def lt(label, cmd):
                return try_(label, lambda: gl.lt_exec(cmd))

            y_lo = t2_lo - 0.06 * span
            y_hi = base + 1.34 * span

            lt("x from", f"layer1.x.from = {FIT_MIN};")
            lt("x to", f"layer1.x.to = {FIT_MAX};")
            lt("x inc", "layer1.x.inc = 0.25;")
            lt("y from", f"layer1.y.from = {y_lo};")
            lt("y to", f"layer1.y.to = {y_hi};")

            lt("x axis both sides", "layer1.x.showAxes = 3;")
            lt("y axis both sides", "layer1.y.showAxes = 3;")
            lt("y major ticks off", "layer1.y.majorTicks = 0;")
            lt("y minor ticks off", "layer1.y.minorTicks = 0;")
            lt("y labels off", "layer1.y.showLabels = 0;")

            lt("x title", "label -xb d-spacing (Å);")
            lt("y title", "label -yl Intensity (a.u.);")

            lt("legend rebuild", "legendupdate iMode:=1;")
            lt("legend font size", "legend.fsize = 11;")
            lt("legend no frame", "legend.background = 0;")
            lt("legend x", f"legend.x = {FIT_MIN + 0.05 * (FIT_MAX - FIT_MIN)};")
            lt("legend y", f"legend.y = {y_hi - 0.10 * (y_hi - y_lo)};")

            rwp_x = FIT_MIN + 0.50 * (FIT_MAX - FIT_MIN)
            rwp_y = y_hi - 0.05 * (y_hi - y_lo)
            lt("rwp annotation",
               f'label -s -a {rwp_x} {rwp_y} -n rwpTag "{caption}";')
            lt("rwp font size", "rwpTag.fsize = 12;")

            lt("layer left", "layer1.left = 16;")
            lt("layer top", "layer1.top = 8;")
            lt("layer width", "layer1.width = 78;")
            lt("layer height", "layer1.height = 78;")

            png = PREVIEW_DIR / f"_origin_preview_{sample}.png"
            res = try_("export preview png", lambda: gp.save_fig(str(png), type="png", width=1600))
            print(f"  preview: {png}  ({res})")

        saved = op.save(str(opju))
        print(f"\n[OK] saved={saved}  ->  {opju}")
        return 0
    except Exception as exc:
        print(f"[ERROR] {exc}")
        traceback.print_exc()
        return 3
    finally:
        log = TOOL_DIR / "_origin_build_log.txt"
        try:
            log.write_text(
                "LabTalk / originpro calls that failed\n"
                + "=" * 50 + "\n"
                + ("\n".join(WARNINGS) if WARNINGS else "(none)")
                + "\n",
                encoding="utf-8",
            )
            print(f"\nwarnings written to {log}  ({len(WARNINGS)} entries)")
        except Exception as exc:
            print(f"could not write log: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
