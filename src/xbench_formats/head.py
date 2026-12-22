"""The first part of a file: its raw bytes, its text encoding and at most 100 lines."""

from __future__ import annotations

import codecs
import re
import zipfile
from pathlib import Path

from .base import MAX_LINES, Head

RAW_BYTES = 4096
TEXT_BYTES = 256 * 1024
# Avantes pads the instrument name with NUL bytes up to the end of its line.
_PADDING = re.compile(rb"(?<!\x00)\x00+(?=\r?\n)")


def decode_bytes(data: bytes, complete: bool = True) -> tuple[str, str]:
    """(text, encoding). Both are empty for binary data.

    complete=False means the data is only the start of a file, so a character cut at the end is fine.
    """
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        even = data[: len(data) - len(data) % 2]
        return even.decode("utf-16", errors="replace"), "utf-16"
    if b"\x00" in data:
        data = _PADDING.sub(b"", data)
        if b"\x00" in data:
            return "", ""
    names = ("utf-8-sig",) if data.startswith(codecs.BOM_UTF8) else ("utf-8", "gb18030")
    for name in names:
        try:
            return codecs.getincrementaldecoder(name)().decode(data, final=complete), name
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1"), "latin-1"


def split_lines(text: str) -> list[str]:
    lines = re.split(r"\r\n|\r|\n", text)
    if lines and not lines[-1]:
        lines.pop()
    return lines


def _zip_names(path: Path) -> tuple[str, ...]:
    try:
        with zipfile.ZipFile(path) as archive:
            return tuple(archive.namelist())
    except Exception:  # noqa: BLE001 - a damaged archive simply has no members
        return ()


def read_head(path: Path | str) -> Head:
    path = Path(path)
    suffix = path.suffix.lower()
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            data = handle.read(TEXT_BYTES)
    except OSError:
        return Head(path, suffix, b"", 0)
    if not data:
        return Head(path, suffix, b"", size)
    zip_names = _zip_names(path) if data.startswith(b"PK\x03\x04") else ()
    complete = size <= len(data)
    text, encoding = decode_bytes(data, complete)
    lines = split_lines(text)
    if not complete and 1 < len(lines) <= MAX_LINES:
        lines.pop()  # the last line is cut off
    return Head(
        path, suffix, data[:RAW_BYTES], size, tuple(lines[:MAX_LINES]), encoding, zip_names
    )
