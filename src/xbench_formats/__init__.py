"""Recognise measurement files by their content and read them."""


def register() -> None:
    """Plugin entry point: add the new data kinds and let XBench look inside files."""
    from .plugin import register as add

    add()
