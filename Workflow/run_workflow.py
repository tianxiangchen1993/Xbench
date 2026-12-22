"""Raw data folder -> cleaned CSV + metrics -> Origin project -> PowerPoint with editable Origin graphs.

    python run_workflow.py DATA_FOLDER [--config settings.json] [--output FOLDER]
    python run_workflow.py DATA_FOLDER --no-origin          cleaning, metrics and previews only
    python run_workflow.py DATA_FOLDER --project X.opju     only the PowerPoint, from a saved project
    python run_workflow.py --check                          is this computer ready?
"""
from __future__ import annotations

import argparse
import csv
import importlib
import json
import struct
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyse as steps  # noqa: E402


def write_tables(out: Path, curves, skipped, config) -> None:
    (out / "cleaned").mkdir(parents=True)
    used = set()
    for curve in curves:
        base = curve.source.replace("/", "__")
        name, n = f"{base}.csv", 1
        while name.casefold() in used:
            n += 1
            name = f"{base}_{n}.csv"
        used.add(name.casefold())
        columns = {curve.x_title: curve.x, curve.y_title: curve.y}
        if curve.sigma is not None:
            columns["Error"] = curve.sigma
        if curve.is_fit:
            columns |= {"Calculated": curve.calc, "Obs - calc": curve.residual}
        with (out / "cleaned" / name).open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(columns)
            writer.writerows(zip(*(values.tolist() for values in columns.values())))
    for name, head, rows in (
        ("cleaning_log.csv", ("file", "type", "recognised as", "because", "rows used", "changed", "check"),
         [(c.source, c.kind, c.recognised, c.because, c.x.size, "; ".join(c.changes), "; ".join(c.warnings))
          for c in curves]
         + [(source, "", "", "", 0, "NOT USED", reason) for source, reason in skipped]),
        ("metrics.csv", ("file", "curve", "quantity", "value", "unit"),
         [(c.source, c.label, q, v, u) for c in curves for q, v, u in c.metrics]),
    ):
        with (out / name).open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(head)
            writer.writerows(rows)
    (out / "settings_used.json").write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")


def draw_previews(folder: Path, figures, panels) -> None:
    """Quick matplotlib pictures of the same plan, to check before opening Origin."""
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure as Canvas
    from matplotlib.ticker import MultipleLocator
    folder.mkdir(parents=True)

    def paint(ax, figure, size: float) -> None:
        for item in figure.series:
            x, y = figure.arrays(item)
            style = dict(ls="", marker="o", ms=2.5, mfc="none", mew=0.6) if item.role == "obs" else dict(lw=1.2)
            ax.plot(x, y, color=item.color, label=item.label, **style)
        low, high = figure.x_range[:2]
        ax.set(xlim=(high, low) if figure.x_reversed else (low, high), ylim=figure.y_range[:2], xlabel=figure.x_title, ylabel=figure.y_title)
        ax.xaxis.set_major_locator(MultipleLocator(figure.x_range[2]))
        ax.yaxis.set_major_locator(MultipleLocator(figure.y_range[2]))
        ax.xaxis.label.set_size(size)
        ax.yaxis.label.set_size(size)
        ax.tick_params(labelsize=size - 1)
        ax.legend(frameon=False, fontsize=size - 1, loc="upper right")

    for figure in figures:
        canvas = Canvas(figsize=(6.4, 4.9), layout="constrained")
        paint(canvas.subplots(), figure, 12)
        canvas.savefig(folder / f"{figure.graph_id}.png", dpi=130)
    for panel in panels:
        canvas = Canvas(figsize=(11, 4.2 * panel.rows), layout="constrained")
        axes = canvas.subplots(panel.rows, panel.cols, squeeze=False).ravel()
        for ax in axes[len(panel.parts):]:
            ax.set_visible(False)
        for ax, part in zip(axes, panel.parts):
            paint(ax, part, 10)
            ax.set_title(part.title, fontsize=11)
        canvas.savefig(folder / f"{panel.graph_id}.png", dpi=110)


def check_computer() -> int:
    ready = True

    def line(ok: bool, text: str, fix: str = "") -> None:
        nonlocal ready
        ready &= ok
        print(f"[{' ok ' if ok else 'FAIL'}] {text}" + (f"\n        {fix}" if fix and not ok else ""))

    line(sys.platform == "win32", f"Windows (found {sys.platform})", "OriginPro and OLE work on Windows only.")
    line(sys.version_info[:2] >= (3, 12) and struct.calcsize("P") == 8, f"64-bit Python 3.12 or later (found {sys.version.split()[0]})")
    for module, package in (("numpy", "numpy"), ("matplotlib", "matplotlib"), ("pptx", "python-pptx"), ("PIL", "pillow")):
        try:
            importlib.import_module(module)
            line(True, package)
        except ImportError as error:
            line(False, f"{package}: {error}", "Run RunXBench.cmd once.")
    if sys.platform == "win32":
        for module in ("pythoncom", "win32clipboard", "originpro"):
            try:
                importlib.import_module(module)
                line(True, module)
            except Exception as error:  # COM problems are not ImportErrors
                line(False, f"{module}: {error}", "Run InstallOriginSupport.cmd.")
        import winreg
        for name, fix in (("Origin.Application", "Start Origin once as administrator so that it registers itself."),
                          ("PowerPoint.Application", "Install desktop PowerPoint; it is needed to edit the embedded graphs.")):
            try:
                winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, name + r"\CLSID"))
                line(True, name)
            except OSError:
                line(False, f"{name} is not registered", fix)
                continue
            try:                                # with several versions installed: which one will run
                print("        registered version:", winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, name + r"\CurVer"))
            except OSError:
                pass
    print("Ready." if ready else "Not ready yet, see the lines marked FAIL.")
    return 0 if ready else 1


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("folder", nargs="?", type=Path)
    cli.add_argument("--config", type=Path)
    cli.add_argument("--output", type=Path, help="new results folder (default: beside the data folder)")
    cli.add_argument("--no-origin", action="store_true")
    cli.add_argument("--project", type=Path, help="use this saved .opju and only make the PowerPoint")
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args(argv)
    if args.check:
        return check_computer()
    if args.folder is None:
        cli.error("give the folder that holds the raw data")
    root = args.folder.resolve()
    if not root.is_dir():
        cli.error(f"{root} is not a folder")
    config = steps.load_config(args.config)
    out = (args.output or root.parent / f"{root.name}_{datetime.now():%Y%m%d_%H%M%S}_XBench").resolve()
    if out == root or (out.exists() and any(out.iterdir())):
        cli.error(f"{out} is not empty; choose a new results folder")

    print(f"Reading {root}")
    curves, skipped, figures, panels = steps.process(root, config, exclude=out)
    for source, reason in skipped:
        print(f"  NOT USED  {source}: {reason}")
    if not curves:
        print("No usable data files found.", file=sys.stderr)
        return 1
    out.mkdir(parents=True, exist_ok=True)
    write_tables(out, curves, skipped, config)
    draw_previews(out / "previews", figures, panels)
    print(f"Cleaned {len(curves)} files, planned {len(figures)} graphs and {len(panels)} combined pages.")
    print(f"Results folder: {out}")
    if args.no_origin:
        return 0
    if sys.platform != "win32":
        print("OriginPro needs Windows. Stopped after the cleaned data and previews.", file=sys.stderr)
        return 2

    import origin_steps as origin
    print("Please leave the clipboard alone until this finishes.")
    say = lambda text: print("  " + text, flush=True)  # noqa: E731
    if args.project:
        project = args.project.resolve(strict=True)
    else:
        project = origin.build_project(figures, panels, out / f"{root.name}.opju", out / "origin_images", say)
        print(f"Origin project: {project}")
    try:
        assets = origin.copy_graphs(project, [*panels, *figures], say)
        deck = origin.build_deck(root.name, out / f"{root.name}.pptx", curves, skipped, figures, panels, assets)
    except Exception as error:
        print(f"The Origin project is saved, but the PowerPoint failed: {error}\n"
              f'Try again with: --project "{project}"', file=sys.stderr)
        return 3
    print(f"PowerPoint: {deck}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
