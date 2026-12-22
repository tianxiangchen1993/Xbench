"""``python -m xbench_core`` — scan a directory and report what XBench sees.

Deliberately read-only.  It exists so the core can be exercised on real data
before any GUI exists, and so a scan result can be pasted into an issue.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .discovery import scan
from .errors import XBenchError
from .naming import parse_identity_mapping
from .plugins import load_plugins
from .readers import DifferenceConvention, fgr_difference_convention, read_typed
from .units import pdf_real_space_resolution, pdf_termination_ripple_period


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xbench-core",
        description="Scan data directory, Report XBench Detected samples, techniques and issues",
    )
    parser.add_argument("root", type=Path, nargs="?", default=Path.cwd(),
                        help="Directory to scan (Defaults to current directory)")
    parser.add_argument("--identity", type=Path, default=None,
                        help="Sample mapping file, Per line source=target")
    parser.add_argument("--inspect", action="store_true",
                        help="Read each file and report rows, column names and Q_max Resolution limit")
    parser.add_argument("--version", action="version", version=f"xbench_core {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = _build_parser().parse_args(argv)

    # Before scanning, so a plugin's kinds are recognised in this run.
    for result in load_plugins():
        if not result.ok:
            print(result.describe(), file=sys.stderr)

    identity = None
    if args.identity is not None:
        try:
            identity = parse_identity_mapping(args.identity.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"Cannot read sample mapping: {exc}", file=sys.stderr)
            return 2

    try:
        inventory = scan(args.root, identity=identity)
    except (XBenchError, NotADirectoryError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    print(inventory.summary())

    if not args.inspect:
        return 0

    print("\n Check each file: ")
    failures = 0
    for sample_id in inventory.sample_ids:
        for found in inventory.groups[sample_id].files:
            try:
                kind, table = read_typed(found.path)
                detail = (
                    f"{table.n_rows} row × {table.n_columns} Column  "
                    f"[{', '.join(table.columns)}]"
                )
                if found.qmax is not None:
                    detail += (
                        f"  Qmax={found.qmax:g}"
                        f" → Δr=π/Qmax={pdf_real_space_resolution(found.qmax):.3f} Å"
                        f", Termination ripple period 2π/Qmax="
                        f"{pdf_termination_ripple_period(found.qmax):.3f} Å"
                    )
                if kind.value == "fgr":
                    # Inside the try: this raises on a four-column .fgr whose
                    # columns are not the contract names, and a traceback is
                    # not an inspection report.
                    convention, offset = fgr_difference_convention(table)
                    if convention is DifferenceConvention.UNKNOWN:
                        detail += "  Difference column is not a simple residual, Do not recalculate automatically"
                    else:
                        detail += f"  Difference convention={convention}, Display offset={offset:+.4f}"
            except XBenchError as exc:
                failures += 1
                print(f"  ✗ {found.path.name}\n     {exc}")
                continue
            print(f"  ✓ {found.path.name}  {detail}")
            for note in table.warnings:
                print(f"     ⚠ {note}")
    if failures:
        print(f"\n{failures} unreadable files.")
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
