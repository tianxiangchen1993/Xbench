"""Run on Windows with licensed Origin/OriginPro. Starts a new automation session.
Verify on your installation. Does not overwrite existing project files."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

# Same colour-blind-safe muted palette as xbench_origin.style.PUBLICATION
PALETTE: tuple[str, ...] = (
    "#4C78A8",
    "#E45756",
    "#54A24B",
    "#B279A2",
    "#F2CF5B",
    "#72B7B2",
    "#9D755D",
    "#79706E",
)
LINE_WIDTH = 1.5


def _safe_name(value: str, fallback: str = "Data") -> str:
    cleaned = "".join("_" if ch in '\\/:*?"<>|' else ch for ch in str(value))
    return cleaned[:64] or fallback


def _unused_default_book(op):
    books = list(op.pages("w"))
    if len(books) != 1:
        return None
    book = books[0]
    if getattr(book, "lname", "") not in ("", "Book1"):
        return None
    return book


def _style_plot(plot, color: str, dashed: bool = False) -> None:
    plot.color = color
    plot.set_float("line.width", LINE_WIDTH)
    if dashed:
        plot.set_cmd("-d 1")


def _prepare_xy(
    df: pd.DataFrame, typ: str, cv_cycles: int
) -> tuple[list[float], list[float], str, str, str, str]:
    """Return (x_vals, y_vals, x_unit, y_unit, x_title, y_title) matching plotting.py."""
    if typ == "CP":
        return (
            (df["time_s"] / 3600.0).tolist(),
            df["potential_V"].tolist(),
            "h",
            "V",
            "Recorded time (h)",
            "Potential (V, as exported)",
        )
    if typ == "CV" and "cycle" in df.columns and cv_cycles > 0:
        max_cycle = df["cycle"].max()
        df = df[df["cycle"] > max_cycle - cv_cycles]
    return (
        df["potential_V"].tolist(),
        (df["current_A"] * 1000.0).tolist(),
        "V",
        "mA",
        "Potential (V, as exported)",
        "Current (mA)",
    )


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("folder", help="Generated origin_import folder")
    p.add_argument("project", help="New .opju path")
    p.add_argument(
        "--cv-cycles",
        type=int,
        default=1,
        help="Number of last CV cycles to plot (default: 1)",
    )
    a = p.parse_args()
    folder = Path(a.folder).resolve()
    project = Path(a.project).resolve()
    if project.exists() or project.suffix.lower() != ".opju":
        raise SystemExit("Use a new .opju path")

    import originpro as op

    items = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    op.set_show(True)

    # Consistent colour per sample across all graphs
    samples = sorted({item["sample"] for item in items})
    sample_colors = {s: PALETTE[idx % len(PALETTE)] for idx, s in enumerate(samples)}

    default_book = _unused_default_book(op)
    book_used = False

    def _new_book(lname: str):
        nonlocal book_used
        if not book_used and default_book is not None:
            book_used = True
            default_book.lname = _safe_name(lname)
            return default_book
        book_used = True
        return op.new_book("w", lname=_safe_name(lname))

    # Load CSVs once
    loaded: list[tuple[dict, pd.DataFrame]] = [
        (item, pd.read_csv(folder / item["file"])) for item in items
    ]

    groups = [
        ("CV", "cv", "CV_last_cycles", f"CV (last {a.cv_cycles} cycle(s))"),
        ("LSV", "pre_cp_candidate", "LSV_pre_CP", "LSV: pre-CP candidates"),
        ("LSV", "post_cp", "LSV_post_CP", "LSV: post-CP candidates"),
        ("CP", "cp", "CP", "CP: raw potential vs recorded time"),
    ]

    # Store LSV records per sample for before/after pair graphs
    lsv_pair_refs: dict[str, list[tuple[dict, pd.DataFrame]]] = {}

    for typ, role, group_name, graph_title in groups:
        selected = [
            (item, df) for item, df in loaded if item["type"] == typ and item["role"] == role
        ]
        if not selected:
            continue

        book = _new_book(group_name)
        sheet = book[0]
        sheet.lname = "Data"

        graph = op.new_graph(lname=_safe_name(graph_title), template="line")
        layer = graph[0]

        seen: dict[str, int] = {}
        x_title = ""
        y_title = ""

        for idx, (item, df) in enumerate(selected):
            sample = item["sample"]
            seen[sample] = seen.get(sample, 0) + 1
            count = seen[sample]
            label = sample if count == 1 else f"{sample} ({count})"
            source_name = Path(item["source"]).name

            x_vals, y_vals, x_unit, y_unit, x_title, y_title = _prepare_xy(df, typ, a.cv_cycles)
            x_col = idx * 2
            y_col = x_col + 1

            x_name = "Potential" if typ != "CP" else "Time"
            sheet.from_list(x_col, x_vals, x_name, x_unit, source_name, axis="X")
            # Keep Y comments empty so `legend -r` uses Long Name (sample label)
            # instead of the raw filename; source_name is preserved on X.
            sheet.from_list(y_col, y_vals, label, y_unit, "", axis="Y")

            plot = layer.add_plot(sheet, y_col, x_col, type="l")
            _style_plot(plot, sample_colors[sample], dashed=(count > 1))

            if typ == "LSV":
                lsv_pair_refs.setdefault(sample, []).append((item, df))

        layer.axis("x").title = x_title
        layer.axis("y").title = y_title
        layer.rescale()
        layer.lt_exec("legend -r")

    # Individual before/after LSV comparison graphs (matching plotting.py)
    pair_samples = [
        s for s in samples
        if len({item["role"] for item, _ in lsv_pair_refs.get(s, [])}) >= 2
    ]
    if pair_samples:
        pair_book = _new_book("LSV_pairs")
        for s_idx, sample in enumerate(pair_samples):
            refs = lsv_pair_refs[sample]
            pair_sheet = pair_book[0] if s_idx == 0 else pair_book.add_sheet()
            pair_sheet.lname = _safe_name(sample)

            graph = op.new_graph(lname=_safe_name(f"{sample}_LSV_pair"), template="line")
            layer = graph[0]
            for c_idx, (item, df) in enumerate(refs):
                is_post = item["role"] == "post_cp"
                role_tag = "post-CP" if is_post else "pre-CP"
                source_name = Path(item["source"]).name
                x_vals, y_vals, x_unit, y_unit, _, _ = _prepare_xy(df, "LSV", a.cv_cycles)
                x_col = c_idx * 2
                y_col = x_col + 1
                pair_sheet.from_list(x_col, x_vals, "Potential", x_unit, source_name, axis="X")
                pair_sheet.from_list(
                    y_col, y_vals, f"{sample} {role_tag} ({source_name})", y_unit, "", axis="Y"
                )
                plot = layer.add_plot(pair_sheet, y_col, x_col, type="l")
                _style_plot(
                    plot,
                    "#E45756" if is_post else "#4C78A8",
                    dashed=is_post,
                )
            layer.axis("x").title = "Potential (V, as exported)"
            layer.axis("y").title = "Current (mA)"
            layer.rescale()
            layer.lt_exec("legend -r")

    op.save(str(project))
    print("Saved:", project)


if __name__ == "__main__":
    main()
