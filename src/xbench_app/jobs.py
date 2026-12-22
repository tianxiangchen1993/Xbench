"""Background work, so the window never freezes.

Every long operation — scanning a beamtime folder, reading a 20,000-point
G(r), driving Origin — runs on a worker thread and reports back through Qt
signals.  Actions are disabled while a job runs and restored together when it
finishes, the same rule Origin-draw used.
"""

from __future__ import annotations

import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from PySide6.QtCore import QObject, Signal

__all__ = ["JobRunner"]


class JobRunner(QObject):
    """Runs one job at a time on a single background thread.

    Signals:
        started: ``(name)`` — a job began.
        finished: ``(name, result)`` — it succeeded.
        failed: ``(name, message, traceback_text)`` — it raised.
        message: ``(text)`` — progress line for the activity log.
        progress: ``(done, total, label)`` — standard §3.5's ``n / N · Writing …``.
            Not every job reports it; a step that never calls :meth:`report_progress`
            just never emits this signal, and callers treat silence as "no
            determinate progress to show."
        busy_changed: ``(is_busy)`` — drives enabling and disabling actions.
    """

    started = Signal(str)
    finished = Signal(str, object)
    failed = Signal(str, str, str)
    message = Signal(str)
    progress = Signal(int, int, str)
    busy_changed = Signal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="xbench-job")
        self._busy = False
        self._shutdown = False

    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def is_shutdown(self) -> bool:
        """True once :meth:`shutdown` has run — this runner accepts no more work.

        A window whose runner is shut down looks completely normal and does
        nothing, so whoever caches windows has to be able to ask.
        """
        return self._shutdown

    @property
    def cancelled(self) -> bool:
        """True when the job in flight should stop at its next checkpoint.

        ``ThreadPoolExecutor`` cannot interrupt a running call, and
        ``concurrent.futures`` installs an atexit hook that *joins* its worker
        thread — so a batch export left running when the window closed would
        keep writing files with no window on screen, and then hold the whole
        interpreter open on exit.  Long loops poll this between items.
        """
        return self._shutdown

    def submit(self, name: str, work: Callable[[], Any]) -> None:
        """Queue ``work``.  Results arrive on the GUI thread via signals."""
        if self._shutdown:
            raise RuntimeError("JobRunner Closed")
        self._set_busy(True)
        self.started.emit(name)

        def _run() -> None:
            try:
                result = work()
            except BaseException as exc:  # reported, never swallowed
                self.failed.emit(name, str(exc), traceback.format_exc())
            else:
                self.finished.emit(name, result)
            finally:
                self._set_busy(False)

        self._executor.submit(_run)

    def _set_busy(self, busy: bool) -> None:
        if busy != self._busy:
            self._busy = busy
            self.busy_changed.emit(busy)

    def log(self, text: str) -> None:
        """Emit a progress line from any thread."""
        self.message.emit(text)

    def report_progress(self, done: int, total: int, label: str = "") -> None:
        """Emit a determinate progress fraction from any thread."""
        self.progress.emit(done, total, label)

    def shutdown(self, *, wait: bool = True) -> None:
        """Stop accepting work; drop everything still queued.

        ``cancel_futures`` clears the queue, and :attr:`cancelled` lets the job
        already running end at its next checkpoint.  Without both, closing a
        window part-way through a 40-sample export left it running invisibly.
        """
        if self._shutdown:
            return
        self._shutdown = True
        self._executor.shutdown(wait=wait, cancel_futures=True)
