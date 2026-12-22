"""The six-state step machine and the gating table, as pure logic.

standard §4 Action requirements is the single source of truth this module implements: each step's
primary action is enabled or disabled by :meth:`WorkflowState.gate_reason`, and
a `None` result is the only "enabled" answer — anything else is the tooltip
explaining why not.  standard §4 also defines the six-symbol badge state machine
(``─ ● ✓ ! ✗ ⤼``); :meth:`WorkflowState.invalidate_from` is the ``⤼`` rule:
changing an upstream step must not leave downstream steps looking finished.

Zero Qt.  The shell wires real widget state into :class:`StepReadiness` and
reads :class:`StepState` back out to paint badges and tooltips.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum

__all__ = ["Step", "StepState", "STATE_SYMBOL", "StepReadiness", "WorkflowState"]


class Step(IntEnum):
    """The five steps, in the fixed order standard §1 describes."""

    SOURCE = 0    # ① Data folder
    OUTPUT = 1    # ② Output folder
    SCAN = 2      # ③ Scan and select
    PARAMS = 3    # ④ Parameters and preview
    EXPORT = 4    # ⑤ Export


class StepState(StrEnum):
    """The six badge states from standard §4."""

    NOT_STARTED = "not_started"   # ─
    IN_PROGRESS = "in_progress"   # ●
    DONE = "done"                 # ✓
    WARNING = "warning"           # !
    FAILED = "failed"             # ✗
    STALE = "stale"               # ⤼


STATE_SYMBOL: dict[StepState, str] = {
    StepState.NOT_STARTED: "─",
    StepState.IN_PROGRESS: "●",
    StepState.DONE: "✓",
    StepState.WARNING: "!",
    StepState.FAILED: "✗",
    StepState.STALE: "⤼",
}


@dataclass(slots=True)
class StepReadiness:
    """Everything the gate table (standard §4) needs to know, updated by the shell.

    Each field is the plain fact a step widget already knows about itself —
    the gate function only combines them, it never re-derives them.
    """

    data_folder_valid: bool = False
    output_folder_valid: bool = False
    output_folder_reason: str = ""
    scan_selection_count: int = 0
    batchable_selection_count: int = 0
    params_valid: bool = True
    params_error: str = ""
    products_selected_count: int = 0
    job_running: bool = False


class WorkflowState:
    """Per-step badge state plus the gate table.  One instance per window."""

    def __init__(self) -> None:
        self._status: dict[Step, StepState] = dict.fromkeys(Step, StepState.NOT_STARTED)
        self.readiness = StepReadiness()

    # ---- badges -----------------------------------------------------------

    def status(self, step: Step) -> StepState:
        return self._status[step]

    def set_status(self, step: Step, state: StepState) -> None:
        self._status[step] = state

    def invalidate_from(self, step: Step) -> None:
        """standard's ``⤼`` rule: everything downstream of ``step`` goes stale.

        Called when something upstream changes after later steps already ran
        — e.g. the data folder is edited after a scan completed.  ``step``
        itself is not touched; only steps strictly after it.
        """
        for candidate in Step:
            if candidate > step:
                self._status[candidate] = StepState.STALE

    # ---- gating (standard §4, the one source of truth) -------------------------

    def gate_reason(self, step: Step) -> str | None:
        """``None`` means the step's primary action is enabled.

        Otherwise the return value is the exact tooltip text to show on the
        disabled button, per standard §4.
        """
        r = self.readiness
        if step is Step.SOURCE:
            return None
        if step is Step.OUTPUT:
            return None
        if step is Step.SCAN:
            if not r.data_folder_valid:
                return "In Step 1, choose an existing data folder"
            if not r.output_folder_valid:
                return r.output_folder_reason or "Output folder cannot be inside the data folder"
            return None
        if step is Step.PARAMS:
            if r.scan_selection_count < 1:
                return "In Step 3, select at least one sample"
            if not r.params_valid:
                return r.params_error or "Invalid parameters, Check parameters on the left"
            return None
        if step is Step.EXPORT:
            if r.batchable_selection_count < 1:
                return "In Step 3, select at least one exportable item"
            if r.products_selected_count < 1:
                return "Select at least one output"
            if r.job_running:
                return "A job is running"
            return None
        raise AssertionError(step)  # pragma: no cover - Step is exhaustive
