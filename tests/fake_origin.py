"""A stand-in for ``originpro``, built to reproduce Origin's real failure modes.

The point of a fake here is not to avoid installing Origin — it is that the
behaviours worth testing (a session that quits Origin it did not start; a save
that reports success but writes nothing; a project that gets clobbered by a
second session) are exactly the ones that are painful to trigger against a real
installation.
"""

from __future__ import annotations

import threading
from pathlib import Path


class FakeOrigin:
    """Records calls, and can be told to fail the way Origin actually fails."""

    def __init__(
        self,
        *,
        already_running: bool = False,
        fail_new_times: int = 0,
        fail_show_times: int = 0,
        save_returns: bool = True,
        save_writes_file: bool = True,
        open_returns: bool = True,
    ) -> None:
        #: ``originpro.po`` is truthy once an Origin application object exists.
        self.po = object() if already_running else None
        self._preexisting = already_running

        self.fail_new_times = fail_new_times
        self.fail_show_times = fail_show_times
        self.save_returns = save_returns
        self.save_writes_file = save_writes_file
        self.open_returns = open_returns

        self.calls: list[str] = []
        self.saved_paths: list[Path] = []
        self.opened_paths: list[tuple[Path, bool]] = []
        self.exited = 0
        self.visible: bool | None = None
        self.threads: set[int] = set()

    def _record(self, name: str) -> None:
        self.calls.append(name)
        self.threads.add(threading.get_ident())

    def set_show(self, visible: bool) -> None:
        self._record("set_show")
        if self.fail_show_times > 0:
            self.fail_show_times -= 1
            raise RuntimeError("Origin Not responding set_show")
        self.visible = visible
        self.po = self.po or object()

    def new(self) -> object:
        self._record("new")
        if self.fail_new_times > 0:
            self.fail_new_times -= 1
            raise RuntimeError("Origin Could not create a project")
        self.po = self.po or object()
        return object()

    def open(self, path: str, readonly: bool = True, asksave: bool = False) -> bool:
        self._record("open")
        self.opened_paths.append((Path(path), readonly))
        return self.open_returns

    def save(self, path: str) -> bool:
        self._record("save")
        target = Path(path)
        self.saved_paths.append(target)
        if self.save_writes_file:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"OPJU-FAKE-PROJECT")
        return self.save_returns

    def detach(self) -> None:
        self._record("detach")

    def exit(self) -> None:
        self._record("exit")
        self.exited += 1
        self.po = None

    # ---- assertions used by the tests ----------------------------------

    @property
    def quit_a_preexisting_origin(self) -> bool:
        """True when this fake was already running and got shut down anyway."""
        return self._preexisting and self.exited > 0
