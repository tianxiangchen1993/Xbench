"""One owned Origin application, and a save that is all-or-nothing.

Two behaviours carried over from ``origin_total_scattering`` because they are
already proven against a real Origin on 66 files:

* **Ownership.** Quit Origin only if *we* started it.  A user who already had
  Origin open must not have it closed underneath them.
* **Transactional save.** Build into ``.partial-<job>.opju``, verify the file
  is non-empty, then ``os.replace`` onto the target.  A crashed export leaves
  the previous project untouched; a target that already exists is never
  overwritten, it gets the next free number.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any, Protocol

from .errors import (
    OriginSaveError,
    OriginSessionError,
    OriginUnavailable,
)

__all__ = [
    "OriginBackend",
    "OriginSession",
    "load_originpro",
    "available_output",
    "transactional_save",
    "JOB_ID_PATTERN",
]

#: Job ids become file names, so they stay to a conservative ASCII set.
JOB_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+$")


class OriginBackend(Protocol):
    """The slice of the ``originpro`` module XBench actually uses.

    Declared as a Protocol so tests can inject a stand-in and so the surface
    XBench depends on stays small and reviewable.
    """

    po: Any

    def set_show(self, visible: bool) -> None: ...
    def new(self) -> Any: ...
    def pages(self, kind: str) -> Iterator[Any]: ...
    def new_book(self, kind: str, *, lname: str) -> Any: ...
    def new_graph(self, *, lname: str, template: str) -> Any: ...
    def open(self, path: str, readonly: bool = ..., asksave: bool = ...) -> bool: ...
    def save(self, path: str) -> bool: ...
    def detach(self) -> None: ...
    def exit(self) -> None: ...


def load_originpro() -> OriginBackend:
    """Import ``originpro``, converting every failure into a clear message.

    The import is deliberately deferred to call time: importing Origin at
    module import would make the whole package unusable on a machine without
    it, and the logic layer must stay importable everywhere.
    """
    try:
        import originpro  # noqa: PLC0415  (deferred on purpose)
    except ImportError as exc:
        raise OriginUnavailable(f"originpro package unavailable ({exc})") from exc
    except OSError as exc:  # COM registration problems surface here
        raise OriginUnavailable(f"Origin COM component unavailable ({exc})") from exc
    return originpro  # type: ignore[return-value]


class OriginSession:
    """Exactly one Origin application, with ownership tracked.

    Use as a context manager.  ``close`` quits Origin only when this session
    started it — determined the same way the proven implementation does it, by
    checking the backend's ``po`` marker after the first call that would have
    launched the application.
    """

    def __init__(
        self,
        backend: OriginBackend,
        *,
        visible: bool = False,
        adopt_existing: bool = False,
    ) -> None:
        """
        Args:
            backend: The ``originpro`` module, or a stand-in.
            visible: Whether the Origin window should be shown.
            adopt_existing: Force "never quit Origin", for the case the check
                below cannot detect (see :attr:`created_origin`).
        """
        self._backend = backend
        self._visible = visible
        # An application object that exists *before* we touch anything means
        # Origin was already up; quitting it would close the user's session.
        self._preexisting = adopt_existing or bool(getattr(backend, "po", None))
        self._created = False
        self._closed = False

    # ---- ownership ------------------------------------------------------

    @property
    def backend(self) -> OriginBackend:
        """Raw Origin API, only for jobs already running on the service thread."""
        return self._backend

    @property
    def created_origin(self) -> bool:
        """True when this session launched Origin and is responsible for it.

        Detection is: ``originpro.po`` was falsy at construction and became
        truthy after one of our calls.

        Known limitation: at the start of a fresh Python process ``po`` is
        falsy even when Origin.exe is already running on the desktop, because
        the COM object has not been created on the Python side yet.  In that
        case ``originpro`` attaches to the running instance and this session
        will believe it started it.  Callers that know better — a GUI that can
        ask the user — should pass ``adopt_existing=True``.
        """
        return self._created

    @property
    def adopted_existing_origin(self) -> bool:
        """True when Origin was already running and must be left alone."""
        return self._preexisting

    def _record_creation(self, completed: bool) -> None:
        if self._preexisting:
            return
        marker = getattr(self._backend, "po", None)
        exists = None if marker is None else bool(marker)
        if exists is True or (exists is None and completed):
            self._created = True

    # ---- lifecycle ------------------------------------------------------

    def __enter__(self) -> OriginSession:
        self.set_visible(self._visible)
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def set_visible(self, visible: bool) -> None:
        """Show or hide the Origin window.  Best effort, retried once.

        Visibility is cosmetic; a failure here must not abort an export, so a
        second failure is swallowed and later calls surface the real problem.
        """
        for attempt in range(2):
            completed = False
            try:
                self._backend.set_show(visible)
                completed = True
                return
            except (OSError, RuntimeError, ValueError):
                if attempt == 1:
                    return
            finally:
                self._record_creation(completed)

    def new_project(self) -> None:
        """Start a fresh project, retrying once through a full restart."""
        last_error: Exception | None = None
        for _ in range(2):
            completed = False
            try:
                self._backend.new()
                completed = True
                return
            except (OSError, RuntimeError, ValueError) as error:
                last_error = error
                self.close()
                self._closed = False
            finally:
                self._record_creation(completed)
        raise OriginSessionError(
            "Origin Could not create a project, Restart Origin then retry"
        ) from last_error

    def open_project(self, path: Path | str, *, readonly: bool = True) -> None:
        """Open an existing project, read-only by default."""
        path = Path(path)
        if not self._backend.open(str(path.resolve()), readonly=readonly, asksave=False):
            raise OriginSessionError(f"Origin Unable to open project: {path}")

    def save_project(self, path: Path | str) -> Path:
        """Save to ``path`` and confirm a non-empty file actually appeared.

        Origin can report success without writing anything; checking the file
        is the only reliable signal.
        """
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        ok = self._backend.save(str(path.resolve()))
        if not ok:
            raise OriginSaveError(path, "Origin of save() reported failure")
        if not path.exists() or path.stat().st_size <= 0:
            raise OriginSaveError(path, "save() reported success, file missing or empty")
        return path

    def close(self) -> None:
        """Release COM, quitting Origin only when this session started it."""
        if self._closed:
            return
        try:
            if self._created:
                self._backend.exit()
            elif self._preexisting and bool(getattr(self._backend, "po", None)):
                detach = getattr(self._backend, "detach", None)
                if callable(detach):
                    detach()
        finally:
            self._created = False
            self._closed = True


def available_output(requested: Path | str) -> Path:
    """``requested`` if free, else ``name_1``, ``name_2``, …

    Nothing already on disk is ever overwritten — the rule that stops a failed
    re-export from destroying a good project.
    """
    requested = Path(requested)
    if not requested.exists():
        return requested
    counter = 1
    while (candidate := requested.with_stem(f"{requested.stem}_{counter}")).exists():
        counter += 1
    return candidate


@contextmanager
def _cleanup_on_failure(path: Path) -> Iterator[None]:
    try:
        yield
    except BaseException:
        with suppress(OSError):
            path.unlink()
        raise


def transactional_save(
    build: Callable[[Path], Any],
    requested_output: Path | str,
    job_id: str,
) -> tuple[Path, Any]:
    """Run ``build(partial_path)``, then atomically move the result into place.

    Args:
        build: Does the actual Origin work and must leave a saved project at
            the path it is given.
        requested_output: Where the user wants the project.  If taken, the next
            free numbered name is used instead.
        job_id: ASCII token used in the temporary file name.

    Returns:
        ``(final_path, build_result)``.

    Raises:
        ValueError: ``job_id`` is empty or has characters unsafe in a file name.
        OriginSaveError: ``build`` finished without leaving a usable file.
        FileExistsError: the target appeared while the job was running.
    """
    job = job_id.strip()
    if not job or JOB_ID_PATTERN.fullmatch(job) is None:
        raise ValueError(
            "job_id must contain ASCII letters, digits, points, underscores or hyphens"
        )

    final_output = available_output(requested_output)
    final_output.parent.mkdir(parents=True, exist_ok=True)
    partial = available_output(final_output.parent / f".partial-{job}.opju")

    with _cleanup_on_failure(partial):
        result = build(partial)
        if not partial.exists() or partial.stat().st_size <= 0:
            raise OriginSaveError(partial, "No valid project file after job completion")
        if final_output.exists():
            raise FileExistsError(
                f"Target created while job was running, Existing file preserved: {final_output}"
            )
        os.replace(partial, final_output)

    return final_output, result
