"""What the XRD, XPS and NMR readers share: safe file access and building a Signal."""

from __future__ import annotations

import functools
import xml.etree.ElementTree as ElementTree
import zipfile
from collections.abc import Callable
from pathlib import Path

import numpy as np

from xbench_core.errors import DataFormatError
from xbench_core.kinds import DataKind
from xbench_core.signals import Axis, Signal

from .base import MAX_CURVES

LIMIT = 200 * 1024 * 1024
_AXES = {
    "two_theta": ("°", False),
    "binding_energy": ("eV", True),
    "kinetic_energy": ("eV", False),
    "chemical_shift": ("ppm", True),
}


def guarded(read: Callable[[Path], list[Signal]]) -> Callable[[Path], list[Signal]]:
    """Whatever goes wrong inside a reader comes out as one DataFormatError sentence."""

    @functools.wraps(read)
    def wrapper(path: Path) -> list[Signal]:
        path = Path(path)
        try:
            curves = read(path)
        except DataFormatError:
            raise
        except OSError as error:
            raise DataFormatError(
                "The file could not be opened; check that it still exists.", path=path
            ) from error
        except Exception as error:
            raise DataFormatError(
                "The file is damaged or incomplete; export it again from the instrument.",
                path=path,
            ) from error
        if not curves:
            raise DataFormatError(
                "The file holds no spectrum; export it again from the instrument.", path=path
            )
        check_count(len(curves), path)
        return curves

    return wrapper


def check_count(count: int, path: Path) -> None:
    if count > MAX_CURVES:
        raise DataFormatError(
            f"The file holds more than {MAX_CURVES} spectra (a map or a series); "
            f"export the ones you need.",
            path=path,
        )


def read_bytes(path: Path) -> bytes:
    if path.stat().st_size > LIMIT:
        raise DataFormatError(
            "The file is larger than 200 MB; export a smaller part of it.", path=path
        )
    return path.read_bytes()


def decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def read_lines(path: Path) -> list[str]:
    return decode(read_bytes(path)).replace("\r\n", "\n").replace("\r", "\n").split("\n")


def parse_xml(data: bytes, path: Path) -> ElementTree.Element:
    plain = data.replace(b"\0", b"")
    if b"<!DOCTYPE" in plain or b"<!ENTITY" in plain:
        raise DataFormatError(
            "The XML file declares a document type, which is refused; export it again.",
            path=path,
        )
    return ElementTree.fromstring(data)


def tag(element: ElementTree.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def find_all(element: ElementTree.Element, name: str) -> list[ElementTree.Element]:
    return [child for child in element.iter() if tag(child) == name]


def zip_member(archive: zipfile.ZipFile, name: str, path: Path) -> bytes:
    if archive.getinfo(name).file_size > LIMIT:
        raise DataFormatError(
            "A part of this archive unpacks to more than 200 MB and is refused.", path=path
        )
    return archive.read(name)


def curve(
    path: Path, x, y, axis: str, quantity: str, kind: str, *, sigma=None, **metadata
) -> Signal:
    """One spectrum, x ascending.  Empty or non-numeric data are refused."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if x.size < 2 or x.shape != y.shape or not np.isfinite(x).all() or not np.isfinite(y).all():
        raise DataFormatError(
            "A spectrum is empty or holds invalid numbers; export the file again.", path=path
        )
    if x[0] > x[-1]:
        x, y = x[::-1], y[::-1]
        sigma = None if sigma is None else sigma[::-1]
    unit, reverse = _AXES[axis]
    metadata = {key: value for key, value in metadata.items() if value not in (None, "", [])}
    return Signal(
        data=y,
        axes=(Axis(axis, x, unit, reversed=reverse),),
        kind=DataKind(kind) if kind in DataKind else None,
        quantity=quantity,
        sigma=sigma,
        metadata=metadata,
    )
