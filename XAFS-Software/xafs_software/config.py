from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml


DEFAULT_CONFIG: dict[str, Any] = {
    "project": {
        "name": "XAFS Software",
        "data_root": "input",
        "output_root": "output",
    },
    "discovery": {
        "exclude_dirs": [
            ".git",
            ".venv",
            "assets",
            "build",
            "dist",
            "docs",
            "output",
            "batch_xafs_outputs*",
            "tests",
            "xafs_software",
        ],
    },
    "plots": {
        "dpi": 600,
        "figure_width": 10,
        "figure_height": 7,
        "k_range": [0.0, 12.0],
        "r_range": [0.0, 4.0],
        "k_weight": 3,
        "wt_cmap": "magma",
    },
    "wavelet_transform": {
        "k_min": 2.0,
        "k_max": 12.0,
        "delta_k": None,
        "r_min": 0.5,
        "r_max": 4.0,
        "delta_r": None,
        "k_weight": 0,
        "wavelet": "morlet",
        "sigma": 1.0,
        "eta": 10.0,
        "n_order": 100,
        "compatibility_mode": True,
    },
    "report": {
        "name": "xafs_report.md",
        "profile": "default",
        "language": "en",
        "structure_reference": None,
        "template_style": "default",
    },
    "xas": {
        "element": None,
        "edge": None,
        "samples": {},
        "files": {},
    },
    "lcf": {
        "enabled": True,
        "label_mode": "original",
        "fix_headers": False,
    },
    "origin": {
        "enabled": False,
        "filename": "xafs_project.opju",
        "show_app": True,
        "new_project_asksave": False,
        "merged_panels": True,
        "export_merged_png": True,
    },
}


def load_config(path: str | Path | None) -> dict[str, Any]:
    config = deepcopy(DEFAULT_CONFIG)
    if path is None:
        return config

    config_path = Path(path)
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with config_path.open("r", encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle) or {}
    if not isinstance(loaded, dict):
        raise ValueError("Config root must be a mapping.")
    return _deep_merge(config, loaded)


def write_default_config(path: str | Path) -> Path:
    config_path = Path(path)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    with config_path.open("w", encoding="utf-8") as handle:
        yaml.safe_dump(DEFAULT_CONFIG, handle, sort_keys=False)
    return config_path


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base
