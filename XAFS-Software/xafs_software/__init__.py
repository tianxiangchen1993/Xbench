"""Clean XAFS analysis pipeline.

The ``xafs_software`` package provides a modular pipeline for scanning,
analysing, plotting, and reporting XAFS data exported from Athena, Artemis,
or similar tools.
"""

from .pipeline import run_pipeline

__version__ = "0.8.0"
__all__ = ["__version__", "run_pipeline"]
