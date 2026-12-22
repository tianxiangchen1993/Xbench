"""One worker thread, one Origin session, jobs run in order.

Origin's COM server is single-instance and thread-affine.  Today three
applications each start their own session and collide.  Every Origin call in
XBench goes through this service instead, which owns exactly one session on
exactly one thread and runs submitted jobs strictly in order — including the
availability check the export pane runs, which is deliberately the same code
path rather than a bare ``import originpro``, so that what the check proves is
what the export will later use.  Get it with :func:`ensure_service`.

A second live service is a programming error, not a race to survive: it is
refused at construction.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import TypeVar

from .errors import OriginConcurrencyError
from .session import OriginBackend, OriginSession, load_originpro

__all__ = ["OriginService", "active_service", "ensure_service", "shutdown_service"]

T = TypeVar("T")

_ACTIVE_LOCK = threading.Lock()
_ACTIVE: OriginService | None = None


def active_service() -> OriginService | None:
    """The live service, if one exists.  For diagnostics and tests."""
    with _ACTIVE_LOCK:
        return _ACTIVE


def ensure_service(**kwargs) -> OriginService:
    """The live service, started if there is not one yet.

    Construction refuses a second service, deliberately — but every caller
    then has to write the same "is there one already?" dance, and the GUI
    simply skipped it by never using the service at all.  This is that dance,
    written once.
    """
    existing = active_service()
    if existing is not None and existing.is_running:
        return existing
    try:
        return OriginService(**kwargs)
    except OriginConcurrencyError:
        current = active_service()
        if current is None:
            raise
        return current


def shutdown_service(*, wait: bool = True) -> None:
    """Close the live service if there is one.  Safe to call when there isn't."""
    service = active_service()
    if service is not None:
        service.shutdown(wait=wait)


class OriginService:
    """Serialises every Origin operation onto a single owned session.

    Example::

        with OriginService() as service:
            path = service.run(lambda s: build_project(s, data, out)).result()

    The callable receives the live :class:`OriginSession`.  It runs on the
    worker thread, so it must not touch the GUI.
    """

    def __init__(
        self,
        backend: OriginBackend | None = None,
        *,
        visible: bool = False,
        adopt_existing: bool = False,
        thread_name: str = "xbench-origin",
    ) -> None:
        global _ACTIVE
        with _ACTIVE_LOCK:
            if _ACTIVE is not None:
                raise OriginConcurrencyError(
                    "An existing OriginService is running.Origin COM uses a single instance, "
                    "Two sessions can interfere with each other. "
                    "Reuse the existing service, or close it first."
                )
            _ACTIVE = self

        self._visible = visible
        self._adopt_existing = adopt_existing
        self._explicit_backend = backend
        self._session: OriginSession | None = None
        self._session_error: BaseException | None = None
        self._shutdown = False
        try:
            self._executor = ThreadPoolExecutor(
                max_workers=1,
                thread_name_prefix=thread_name,
                initializer=self._open_session,
            )
        except BaseException:
            self._release()
            raise

    # ---- worker-thread setup -------------------------------------------

    def _open_session(self) -> None:
        """Runs once, on the worker thread — where the COM session must live."""
        try:
            backend = self._explicit_backend or load_originpro()
            session = OriginSession(
                backend, visible=self._visible, adopt_existing=self._adopt_existing
            )
            session.set_visible(self._visible)
            self._session = session
        except BaseException as exc:  # reported to the first job, not swallowed
            self._session_error = exc

    def _session_or_raise(self) -> OriginSession:
        if self._session_error is not None:
            raise self._session_error
        if self._session is None:
            raise RuntimeError("Origin No session established")
        return self._session

    # ---- public API -----------------------------------------------------

    @property
    def visible(self) -> bool:
        return self._visible

    @property
    def is_running(self) -> bool:
        return not self._shutdown

    def run(self, job: Callable[[OriginSession], T]) -> Future[T]:
        """Queue ``job`` and return its future.  Jobs run in submission order."""
        if self._shutdown:
            raise RuntimeError("OriginService Closed, Cannot submit more jobs")

        def _wrapped() -> T:
            return job(self._session_or_raise())

        return self._executor.submit(_wrapped)

    def run_sync(self, job: Callable[[OriginSession], T]) -> T:
        """Queue ``job`` and wait for it, re-raising its exception here."""
        return self.run(job).result()

    def set_visible(self, visible: bool) -> Future[None]:
        """Show or hide Origin.  Queued like any other job, never out of band."""
        self._visible = visible

        def _job(session: OriginSession) -> None:
            session.set_visible(visible)

        return self.run(_job)

    def shutdown(self, *, wait: bool = True) -> None:
        """Finish queued jobs, close the session, release the singleton slot."""
        if self._shutdown:
            return
        self._shutdown = True
        try:
            if self._session is not None:
                close = self._executor.submit(self._close_session)
                if wait:
                    close.result()
        finally:
            self._executor.shutdown(wait=wait)
            self._release()

    def _close_session(self) -> None:
        session, self._session = self._session, None
        if session is not None:
            session.close()

    def _release(self) -> None:
        global _ACTIVE
        with _ACTIVE_LOCK:
            if _ACTIVE is self:
                _ACTIVE = None

    def __enter__(self) -> OriginService:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.shutdown()
