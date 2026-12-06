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
        description="扫描数据目录，报告 XBench 识别到的样品、技术与问题",
    )
    parser.add_argument("root", type=Path, nargs="?", default=Path.cwd(),
                        help="要扫描的数据目录（默认当前目录）")
    parser.add_argument("--identity", type=Path, default=None,
                        help="样品身份映射文件，每行 source=target")
    parser.add_argument("--inspect", action="store_true",
                        help="逐个读取文件并报告行数、列名与 Q_max 分辨率极限")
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
            print(f"样品身份映射读取失败：{exc}", file=sys.stderr)
            return 2

    try:
        inventory = scan(args.root, identity=identity)
    except (XBenchError, NotADirectoryError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    print(inventory.summary())

    if not args.inspect:
        return 0

    print("\n逐文件检查：")
    failures = 0
    for sample_id in inventory.sample_ids:
        for found in inventory.groups[sample_id].files:
            try:
                kind, table = read_typed(found.path)
                detail = (
                    f"{table.n_rows} 行 × {table.n_columns} 列  "
                    f"[{', '.join(table.columns)}]"
                )
                if found.qmax is not None:
                    detail += (
                        f"  Qmax={found.qmax:g}"
                        f" → Δr=π/Qmax={pdf_real_space_resolution(found.qmax):.3f} Å"
                        f"，截断振荡周期 2π/Qmax="
                        f"{pdf_termination_ripple_period(found.qmax):.3f} Å"
                    )
                if kind.value == "fgr":
                    # Inside the try: this raises on a four-column .fgr whose
                    # columns are not the contract names, and a traceback is
                    # not an inspection report.
                    convention, offset = fgr_difference_convention(table)
                    if convention is DifferenceConvention.UNKNOWN:
                        detail += "  差值列不是简单残差，勿直接重算"
                    else:
                        detail += f"  差值约定={convention}，显示偏移={offset:+.4f}"
            except XBenchError as exc:
                failures += 1
                print(f"  ✗ {found.path.name}\n     {exc}")
                continue
            print(f"  ✓ {found.path.name}  {detail}")
            for note in table.warnings:
                print(f"     ⚠ {note}")
    if failures:
        print(f"\n{failures} 个文件无法读取。")
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
