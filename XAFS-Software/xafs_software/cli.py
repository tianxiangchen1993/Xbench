from __future__ import annotations

import argparse
from pathlib import Path
from typing import Sequence

from .config import load_config, write_default_config
from .discovery import discover_samples
from .models import PipelineResult
from .pipeline import run_pipeline


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    command = args.command or "run"
    if command == "init-config":
        path = write_default_config(args.path)
        print(f"Wrote config: {path}")
        return 0
    if command == "scan":
        config = load_config(args.config)
        data_root = Path(args.data_root or config["project"]["data_root"])
        excluded = set(config.get("discovery", {}).get("exclude_dirs", []))
        samples = discover_samples(data_root, excluded)
        if not samples:
            print(f"No samples found under: {data_root}")
            return 0
        for sample in samples:
            roles = ", ".join(f"{role}={len(files)}" for role, files in sorted(sample.files.items()))
            print(f"{sample.name}: {roles}")
        return 0
    if command == "run":
        result = run_pipeline(
            args.config,
            data_root=args.data_root,
            output_root=args.output_root,
            generate_origin=args.generate_origin,
            origin_only=bool(getattr(args, "origin_only", False)),
        )
        print(f"Processed samples: {len(result.samples)}")
        if result.report_path is not None:
            print(f"Report: {result.report_path}")
        if result.manifest_path is not None:
            print(f"Manifest: {result.manifest_path}")
        for artifact in result.artifacts:
            print(f"Artifact: {artifact}")
        for warning in _pipeline_warnings(result):
            print(f"Warning: {warning}")
        return 0
    if command == "wt":
        from .wavelet import WTConfig, write_wt_artifacts

        config = load_config(args.config)
        defaults = config.get("wavelet_transform", {})
        wt_config = WTConfig(
            k_min=args.k_min if args.k_min is not None else defaults.get("k_min"),
            k_max=args.k_max if args.k_max is not None else defaults.get("k_max"),
            delta_k=args.delta_k if args.delta_k is not None else defaults.get("delta_k"),
            r_min=args.r_min if args.r_min is not None else float(defaults.get("r_min", 0.5)),
            r_max=args.r_max if args.r_max is not None else float(defaults.get("r_max", 4.0)),
            delta_r=args.delta_r if args.delta_r is not None else defaults.get("delta_r"),
            k_weight=args.k_weight if args.k_weight is not None else int(defaults.get("k_weight", 0)),
            wavelet=args.wavelet or str(defaults.get("wavelet", "morlet")),
            sigma=args.sigma if args.sigma is not None else float(defaults.get("sigma", 1.0)),
            eta=args.eta if args.eta is not None else float(defaults.get("eta", 10.0)),
            n_order=args.n_order if args.n_order is not None else float(defaults.get("n_order", 100)),
            compatibility_mode=(
                False if args.corrected_window else bool(defaults.get("compatibility_mode", True))
            ),
        )
        artifacts = write_wt_artifacts(
            args.input,
            config=wt_config,
            output_dir=args.output_dir,
            k_column=args.k_column - 1 if args.k_column is not None else None,
            chi_columns=tuple(column - 1 for column in args.chi_columns) if args.chi_columns else None,
            cmap=args.cmap or str(config.get("plots", {}).get("wt_cmap", "magma")),
            dpi=args.dpi or int(config.get("plots", {}).get("dpi", 600)),
        )
        print(f"WT data: {artifacts.txt_path}")
        print(f"WT parameters: {artifacts.parameters_path}")
        for image_path in artifacts.image_paths:
            print(f"WT figure: {image_path}")
        return 0

    parser.error(f"Unknown command: {command}")
    return 2


def _build_parser() -> argparse.ArgumentParser:
    from . import __version__

    parser = argparse.ArgumentParser(description="XAFS analysis pipeline")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command")

    run_parser = subparsers.add_parser("run", help="Run the full pipeline")
    _add_common_args(run_parser)

    scan_parser = subparsers.add_parser("scan", help="List discovered samples")
    _add_common_args(scan_parser)

    init_parser = subparsers.add_parser("init-config", help="Write a default config file")
    init_parser.add_argument("--path", default="config.yaml", help="Destination config path")

    wt_parser = subparsers.add_parser("wt", help="Transform Athena chi(k) data and draw WT-EXAFS maps")
    wt_parser.add_argument("input", type=Path, help="Athena .chi/.chik/.chik2/.chik3 file")
    wt_parser.add_argument("--config", default="config.yaml", help="Config YAML path")
    wt_parser.add_argument("--output-dir", type=Path, default=None, help="Output folder; defaults to input folder")
    wt_parser.add_argument("--k-column", type=int, default=None, help="One-based k column; auto-detected by default")
    wt_parser.add_argument("--chi-columns", type=int, nargs="+", help="One-based chi(k) columns")
    wt_parser.add_argument("--k-min", type=float)
    wt_parser.add_argument("--k-max", type=float)
    wt_parser.add_argument("--delta-k", type=float)
    wt_parser.add_argument("--r-min", type=float)
    wt_parser.add_argument("--r-max", type=float)
    wt_parser.add_argument("--delta-r", type=float)
    wt_parser.add_argument("--k-weight", type=int, choices=(0, 1, 2, 3))
    wt_parser.add_argument("--wavelet", choices=("morlet", "cauchy"))
    wt_parser.add_argument("--sigma", type=float)
    wt_parser.add_argument("--eta", type=float)
    wt_parser.add_argument("--n-order", type=float)
    wt_parser.add_argument("--cmap")
    wt_parser.add_argument("--dpi", type=int)
    wt_parser.add_argument("--corrected-window", action="store_true")

    _add_common_args(parser)
    return parser


def _add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", default="config.yaml", help="Config YAML path")
    parser.add_argument("--data-root", default=None, help="Override input data root")
    parser.add_argument("--output-root", default=None, help="Override output root")
    parser.add_argument(
        "--origin",
        dest="generate_origin",
        action="store_true",
        default=None,
        help="Generate an OriginPro .opju project for the run",
    )
    parser.add_argument(
        "--no-origin",
        dest="generate_origin",
        action="store_false",
        help="Disable OriginPro project generation even if enabled in config",
    )
    parser.add_argument(
        "--origin-only",
        dest="origin_only",
        action="store_true",
        help="Export the OriginPro project and its merged PNGs without the analysis report or tables",
    )


def _pipeline_warnings(result: PipelineResult) -> list[str]:
    warnings: list[str] = []
    for sample_result in getattr(result, "samples", []):
        warnings.extend(str(warning) for warning in getattr(sample_result, "warnings", []))
    return list(dict.fromkeys(warnings))


if __name__ == "__main__":
    raise SystemExit(main())
