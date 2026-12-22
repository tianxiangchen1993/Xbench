from __future__ import annotations

import argparse
from pathlib import Path

from topas_report_renderer import render_report_excel, render_report_pdf
from topas_report_service import build_report, write_report_artifacts


def main() -> int:
    parser = argparse.ArgumentParser(description="Build TOPAS Rietveld report artifacts")
    parser.add_argument("--root", required=True, type=Path, help="TOPAS result root")
    parser.add_argument("--output", type=Path, default=Path("01_Report"))
    parser.add_argument(
        "--pdf",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="also generate the PDF report (default: enabled)",
    )
    parser.add_argument(
        "--xlsx",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="also generate the Excel report (default: enabled)",
    )
    parser.add_argument(
        "--include-reflections",
        action="store_true",
        help="append complete phase reflection tables to the PDF; disabled by default because ND HKL files can be very large",
    )
    args = parser.parse_args()
    document = build_report(args.root)
    json_path, diagnostics_path = write_report_artifacts(document, args.output)
    print(f"methods={len(document.methods)} diagnostics={len(document.diagnostics)}")
    print(json_path)
    print(diagnostics_path)
    if args.pdf:
        pdf_path = render_report_pdf(
            document,
            args.output / "Rietveld_Report.pdf",
            include_reflections=args.include_reflections,
        )
        print(pdf_path)
    if args.xlsx:
        xlsx_path = render_report_excel(document, args.output / "Rietveld_Report.xlsx")
        print(xlsx_path)
    return 0 if not any(item.severity == "error" for item in document.diagnostics) else 2


if __name__ == "__main__":
    raise SystemExit(main())
