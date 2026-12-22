"""Finding, provisioning and launching the legacy tools.

The old tools keep running as separate processes with their own GUI toolkits —
that is what makes this cheap, since CustomTkinter / PyQt6 / ttk never meet
inside one interpreter.

**Which Python they use changed after testing on a second machine.**  Each
tool's ``.bat`` hunts for an interpreter on the local machine: XAFS-Plotter
tries the active Conda env, then ``py -3``, then PATH; TOPAS's launcher points
at a ``machine-specific environment``.  On a computer
where those were never set up, every one of them fails with a message telling
you to install Python — which is exactly the "Environment mismatch" problem when the
folder is synced between machines.

So the entry point preferred here is the tool's ``.py``, launched with
**XBench's own 3.12 interpreter**.  Their dependency sets fit together in one
environment (nothing imports two GUI toolkits in one process), so one venv per
machine — created automatically — replaces three per-machine setups.  The
``.bat`` remains as a fallback for a machine that really does have the original
environment, and every command stays editable in the UI.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "ExternalTool",
    "LEGACY_TOOLS",
    "Detection",
    "detect",
    "launch",
    "missing_modules",
    "install_commands",
    "optional_install_commands",
    "missing_optional_modules",
    "ensurepip_command",
    "declares_inline_dependencies",
]


@dataclass(frozen=True, slots=True)
class ExternalTool:
    """A legacy tool the launcher can start."""

    key: str
    name: str
    description: str
    #: Directory names to look for, relative to the AI-Projects root.
    folder_names: tuple[str, ...]
    #: Preferred entry points inside that folder, best first.  A ``.py`` comes
    #: first so the tool runs on XBench's interpreter and needs no per-machine
    #: setup of its own.
    entry_points: tuple[str, ...]
    #: Import names that must resolve before this tool can start.
    modules: tuple[str, ...] = ()
    #: pip names installed to satisfy ``modules``.
    packages: tuple[str, ...] = ()
    #: Extras that only work on Windows with a licence; missing does not stop
    #: the tool from starting, but it does disable part of what it does — so
    #: it is reported rather than ignored.
    optional_modules: tuple[str, ...] = ()
    #: pip names for :attr:`optional_modules`, installed best-effort.
    optional_packages: tuple[str, ...] = ()


LEGACY_TOOLS: tuple[ExternalTool, ...] = (
    ExternalTool(
        key="xafs",
        name="XAFS-Plotter",
        description="Original XAS Tools: LCF, Wavelet transform, Word Report",
        folder_names=("XAFS-Software",),
        entry_points=("xafs_gui.py", "run_xafs_plotter.bat"),
        modules=("customtkinter", "pandas", "yaml", "docx", "pptx", "openpyxl"),
        packages=(
            "customtkinter", "pandas", "pyyaml", "python-docx",
            "python-pptx", "openpyxl", "xlrd",
        ),
        optional_modules=("originpro",),
        optional_packages=("originpro", "pywin32"),
    ),
    ExternalTool(
        key="topas",
        name="TOPAS Lab Console",
        description="Original Rietveld Tools: Multiphase HKL, Batch export, Excel Report",
        folder_names=("TOPAS_data-processing-plot",),
        entry_points=("topas_multiphase_gui.py", "run_topas_multiphase_gui.bat"),
        modules=("PySide6", "pandas", "openpyxl", "reportlab"),
        packages=("PySide6", "pandas", "openpyxl", "reportlab"),
        optional_modules=("originpro",),
        optional_packages=("originpro", "pywin32"),
    ),
    ExternalTool(
        key="electrochem",
        name="Electrochem Research Studio",
        description="Analyze CHI760E CV, LSV and CP data in a local browser.",
        # Sits inside xbench itself; also searched next to it for standalone installs.
        # run.py is preferred: it starts the server on XBench's interpreter and
        # opens the browser automatically.  Start_Windows.bat is a fallback that
        # builds its own venv — it works on a machine without XBench's environment.
        folder_names=("ElectrochemWeb",),
        entry_points=("run.py", "Start_Windows.bat"),
        modules=("fastapi", "uvicorn", "numpy", "pandas", "matplotlib", "plotly"),
        packages=(
            "fastapi", "uvicorn[standard]", "python-multipart",
            "numpy", "pandas", "matplotlib", "plotly",
        ),
        # originpro enables the OriginPro tab (runs origin_import.py as a
        # subprocess).  Absent without an Origin licence; the web UI degrades
        # gracefully (the tab shows an error, the other four tabs still work).
        optional_modules=("originpro",),
        optional_packages=("originpro", "pywin32"),
    ),
)


@dataclass(slots=True)
class Detection:
    """Where a tool was found, and how it would be started."""

    tool: ExternalTool
    path: Path | None = None
    command: list[str] = field(default_factory=list)
    note: str = ""
    missing: tuple[str, ...] = ()
    missing_optional: tuple[str, ...] = ()

    @property
    def found(self) -> bool:
        return self.path is not None and bool(self.command)

    @property
    def uses_uv_script(self) -> bool:
        """True when uv builds the environment from the script's own header.

        Then this venv's contents are not the relevant question at all, so no
        dependency check and no Install dependencies button.
        """
        return len(self.command) >= 3 and self.command[1:3] == ["run", "--script"]

    @property
    def uses_our_interpreter(self) -> bool:
        """True when this launches the ``.py`` on XBench's own Python.

        Only then do :attr:`missing` and :func:`install_packages` apply — a
        ``.bat`` brings whatever interpreter the machine gives it.
        """
        return bool(self.command) and self.command[0] == sys.executable

    @property
    def ready(self) -> bool:
        return self.found and not self.missing

    @property
    def blocking_note(self) -> str:
        if not self.found:
            return self.note
        if self.missing:
            return "Missing dependencies: " + ", ".join(self.missing)
        return ""

    @property
    def environment_note(self) -> str:
        """One line on where this tool's dependencies come from."""
        if not self.found:
            return ""
        if self.uses_uv_script:
            return "Uses dependencies declared in the script via uv"
        if self.uses_our_interpreter:
            return "Uses the XBench Python environment"
        return "Use the tool launcher"

    @property
    def optional_note(self) -> str:
        """What still will not work even though the tool can start."""
        if not self.found or self.missing or not self.missing_optional:
            return ""
        if "originpro" in self.missing_optional:
            return "Available. Install originpro to enable Origin export."
        return "Available. Missing optional packages: " + ", ".join(self.missing_optional)

    @property
    def display_command(self) -> str:
        return subprocess.list2cmdline(self.command) if self.command else ""


def _search_roots(start: Path) -> list[Path]:
    """Directories worth searching: the repo, its parent, and its grandparent.

    The legacy tools sit beside this one under ``AI-Projects``; the extra
    ``XRD+XAS+PDF`` root is where this repository itself lives.
    """
    roots = [start, start.parent, start.parent.parent]
    roots.append(start.parent.parent / "XRD+XAS+PDF")
    seen: list[Path] = []
    for root in roots:
        if root.is_dir() and root not in seen:
            seen.append(root)
    return seen


#: PEP 723 inline script metadata: ``# /// script`` … ``# ///``.
_PEP723_RE = re.compile(
    r"(?m)^# /// script\s*$.*?^# ///\s*$", re.DOTALL
)


def declares_inline_dependencies(entry: Path) -> bool:
    """True when this script carries a PEP 723 ``# /// script`` block.

    Such a script states its own dependencies, and ``uv run --script`` builds
    an environment satisfying them.  Running it on some *other* interpreter
    silently ignores that declaration — which is exactly how
    ``origin_total_scattering_gui.py`` came to start normally and then fail the
    moment it drove Origin: its header asks for ``originpro>=1.1.13``, XBench's
    venv did not have it, and the worker child (spawned with ``sys.executable``)
    inherited the interpreter without it.
    """
    try:
        head = entry.read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        return False
    return _PEP723_RE.search(head) is not None


def _command_for(entry: Path) -> list[str]:
    """How to start one entry point.

    Three cases, in order of what the file itself tells us:

    1. A ``.py`` **with PEP 723 inline metadata** runs under ``uv run
       --script``.  That honours the dependencies it declares, and it is still
       portable — uv resolves them per machine, which was the whole point of
       moving off the hand-built Conda environments.
    2. A plain ``.py`` runs on **this** interpreter.  XBench's venv is created
       automatically on whatever machine it lands on, so the tool stops
       depending on an environment that exists on one computer and not the next.
       Its packages go in via the Install dependencies button.
    3. A ``.bat`` / ``.cmd`` runs directly (see below).

    A ``.bat`` / ``.cmd`` is run directly and gets its own console so the
    legacy launcher's diagnostics stay readable.  Wrapping it in
    ``cmd /c start ""`` used to be the approach, but that extra empty-title
    argument does not survive being displayed and re-parsed, which is what
    produced ``Windows Cannot find '\\' File``.
    """
    suffix = entry.suffix.lower()
    if suffix == ".py":
        uv = shutil.which("uv")
        if uv and declares_inline_dependencies(entry):
            return [uv, "run", "--script", str(entry)]
        return [sys.executable, str(entry)]
    return [str(entry)]


def missing_modules(tool: ExternalTool) -> tuple[str, ...]:
    """Required imports this interpreter cannot resolve.

    ``optional_modules`` are excluded: ``originpro`` is absent on any machine
    without an Origin licence, and the tools already degrade gracefully there.
    """
    absent: list[str] = []
    for name in tool.modules:
        try:
            spec = importlib.util.find_spec(name)
            if spec is None or spec.origin is None:
                absent.append(name)
        except (ImportError, ValueError):
            absent.append(name)
    return tuple(absent)


def missing_optional_modules(tool: ExternalTool) -> tuple[str, ...]:
    """Optional imports this interpreter cannot resolve.

    Not fatal — but not silent either.  ``originpro`` is the case that matters:
    since v0.6.0 the legacy tools run on **XBench's** interpreter, and if
    ``originpro`` was installed into the tool's old per-machine environment
    rather than this one, the tool starts fine and then fails the moment it
    tries to drive Origin.  That is the Failed you get with no explanation.
    """
    absent: list[str] = []
    for name in tool.optional_modules:
        try:
            if importlib.util.find_spec(name) is None:
                absent.append(name)
        except (ImportError, ValueError):
            absent.append(name)
    return tuple(absent)


def _pip_commands(packages: tuple[str, ...]) -> list[list[str]]:
    """Ways to install into **this** venv, best first.

    ``uv venv`` — which is how ``_setup_env.cmd`` builds the environment —
    creates a venv with **no pip in it**.  So ``python -m pip install`` fails
    immediately with ``No module named pip``, which is exactly what
    “Dependency installation failed” was.  The ``.cmd`` files already knew to prefer ``uv pip``;
    this is that same knowledge, in the code that the button actually runs.

    Order: ``uv`` if it is on PATH, then ``python -m pip`` (works for a venv
    built by ``py -m venv``), then bootstrap pip with ``ensurepip`` and retry.
    """
    if not packages:
        return []
    commands: list[list[str]] = []
    uv = shutil.which("uv")
    if uv:
        # --link-mode=copy, not uv's default hardlink.  On this group's
        # machines cloud storage's cloud-files filter driver refuses them:
        #   os error 396 —— Cloud operation blocked by incompatible hard links
        # which is what killed the customtkinter install half-way through.
        # uv prints this advice itself when the hardlink fails; doing it up
        # front costs a little disk and removes the failure mode.
        commands.append(
            [uv, "pip", "install", "--link-mode=copy",
             "--python", sys.executable, *packages]
        )
    commands.append([sys.executable, "-m", "pip", "install", *packages])
    return commands


def install_commands(tool: ExternalTool) -> list[list[str]]:
    """Candidate commands for the tool's **required** packages.

    Returned rather than run, so the caller can put them on a worker thread and
    show their output — a silent multi-minute install looks like a hang.
    """
    return _pip_commands(tool.packages)


def optional_install_commands(tool: ExternalTool) -> list[list[str]]:
    """Candidates for the optional extras.  Failure here is reported, not fatal."""
    return _pip_commands(tool.optional_packages)


def ensurepip_command() -> list[str]:
    """Bootstrap pip into a venv that has none, as a last resort."""
    return [sys.executable, "-m", "ensurepip", "--upgrade"]


def detect(tool: ExternalTool, start: Path | None = None) -> Detection:
    """Look for ``tool`` near this installation."""
    # Search bundled tools first, then tools installed next to the checkout.
    start = start or Path(__file__).resolve().parents[2]
    for root in _search_roots(start):
        for folder_name in tool.folder_names:
            folder = root / folder_name
            if not folder.is_dir():
                continue
            for entry_name in tool.entry_points:
                entry = folder / entry_name
                if entry.exists():
                    command = _command_for(entry)
                    absent = (
                        missing_modules(tool)
                        if command and command[0] == sys.executable
                        else ()
                    )
                    ours = bool(command) and command[0] == sys.executable
                    return Detection(
                        tool=tool,
                        path=entry,
                        command=command,
                        note=f"in {folder} Found {entry.name}",
                        missing=absent,
                        missing_optional=missing_optional_modules(tool) if ours else (),
                    )
            return Detection(
                tool=tool,
                path=None,
                note=f"No entry point in {folder}. Expected {' or '.join(tool.entry_points)}",
            )
    return Detection(tool=tool, path=None, note="Tool directory not found")


def launch(
    command: list[str] | str,
    cwd: Path | None = None,
    log_path: Path | None = None,
) -> subprocess.Popen:
    """Start a legacy tool in its own console, independent of this process.

    Args:
        command: The detected argument **list**, or a **string** the user typed
            into the override field.

    Why the two types matter: a Windows path is full of backslashes, and
    round-tripping a list through ``list2cmdline`` and back through
    ``shlex.split`` mangles them — that is the bug behind
    ``Windows Cannot find '\\' File``.  So a detected command is passed through as a
    list and never re-parsed, and an edited one is handed to the shell as a
    string so cmd.exe applies its own quoting rules rather than ours.

    A new console rather than a detached process: the old launchers print
    version and dependency checks that are the first thing to read when one of
    them fails to start.  Either way it outlives XBench, so closing this window
    cannot kill a refinement someone is part-way through.
    """
    if not command or (isinstance(command, str) and not command.strip()):
        raise ValueError("Launch command is empty")

    if log_path is not None:
        # Everything the tool prints goes to a file we can show.  With a new
        # console instead, a tool that fails on import prints its traceback and
        # exits — and the console closes with it, so all the user sees is that
        # nothing happened.  That is“Open failed”with no way to find out why.
        log_path.parent.mkdir(parents=True, exist_ok=True)
        creationflags = 0
        if os.name == "nt":  # pragma: no cover - Windows only
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        handle = log_path.open("w", encoding="utf-8", errors="replace")
        try:
            return subprocess.Popen(
                command,
                cwd=str(cwd) if cwd else None,
                stdout=handle,
                stderr=subprocess.STDOUT,
                shell=isinstance(command, str),
                creationflags=creationflags,
                close_fds=True,
            )
        finally:
            handle.close()  # the child holds its own duplicate

    creationflags = 0
    if os.name == "nt":  # pragma: no cover - Windows only
        creationflags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)

    return subprocess.Popen(
        command,
        cwd=str(cwd) if cwd else None,
        shell=isinstance(command, str),
        creationflags=creationflags,
        close_fds=True,
    )
