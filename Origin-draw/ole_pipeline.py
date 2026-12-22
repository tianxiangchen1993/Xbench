"""Export a selected dataset to OPJU + PPTX, or retry only the PowerPoint stage."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
from uuid import uuid4

from origin_job_protocol import PROTOCOL_VERSION, JobAction, OriginJobRequest, parse_origin_job_request_json
from origin_total_scattering import available_output, discover_data


def main() -> int:
    cli = argparse.ArgumentParser(description="Origin graph layouts and PowerPoint native object export")
    cli.add_argument("folder", nargs="?", type=Path, help="Input directory")
    cli.add_argument("--output", type=Path, help="New project .opju Path")
    cli.add_argument("--request", type=Path, help="Web Job request.json, Reuse options and axis limits")
    cli.add_argument("--project", type=Path, help="Reopen an existing project read-only, Export only PPTX")
    args = cli.parse_args()
    if args.request:
        if args.output or args.folder or not args.project:
            cli.error("--request requires --project together, Do not also specify folder or --output")
        request = parse_origin_job_request_json(args.request.read_text(encoding="utf-8-sig"))
    else:
        if args.folder is None:
            cli.error("Specify an input directory")
        folder = args.folder.resolve()
        path = (args.output or folder / f"{folder.name}_Origin.opju").resolve()
        if path.suffix.casefold() != ".opju":
            cli.error("--output must be .opju")
        path = available_output(path, powerpoint=True)
        selected = tuple(f.path.relative_to(folder).as_posix() for f in discover_data(folder))
        if not selected:
            cli.error("No data in directory")
        request = OriginJobRequest(PROTOCOL_VERSION, uuid4().hex, JobAction.EXPORT, folder, path,
                                   path.parent / (path.stem + "_preview"), "auto", "auto", {},
                                   selected_files=selected, compose=True, powerpoint=True)
    if args.project:
        from origin_powerpoint import export_powerpoint
        project = args.project.resolve(strict=True)
        if project.suffix.casefold() != ".opju":
            cli.error("Only supported .opju Project")
        print(export_powerpoint(request, project, lambda phase, message: print(message, flush=True)))
    else:
        from origin_worker import _export
        for name, result in _export(request).items():
            print(name, result)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Report generation failed  {exc}", file=sys.stderr)
        raise SystemExit(1)
