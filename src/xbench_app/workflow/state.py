"""The six-state step machine and the gating table, as pure logic.

规范 §4 门禁表 is the single source of truth this module implements: each step's
primary action is enabled or disabled by :meth:`WorkflowState.gate_reason`, and
a `None` result is the only "enabled" answer — anything else is the tooltip
explaining why not.  规范 §4 also defines the six-symbol badge state machine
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
    """The five steps, in the fixed order 规范 §1 describes."""

    SOURCE = 0    # ① 数据文件夹
    OUTPUT = 1    # ② 输出文件夹
    SCAN = 2      # ③ 扫描与选样
    PARAMS = 3    # ④ 参数与预览
    EXPORT = 4    # ⑤ 导出


class StepState(StrEnum):
    """The six badge states from 规范 §4."""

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
    """Everything the gate table (规范 §4) needs to know, updated by the shell.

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
        """规范's ``⤼`` rule: everything downstream of ``step`` goes stale.

        Called when something upstream changes after later steps already ran
        — e.g. the data folder is edited after a scan completed.  ``step``
        itself is not touched; only steps strictly after it.
        """
        for candidate in Step:
            if candidate > step:
                self._status[candidate] = StepState.STALE

    # ---- gating (规范 §4, the one source of truth) -------------------------

    def gate_reason(self, step: Step) -> str | None:
        """``None`` means the step's primary action is enabled.

        Otherwise the return value is the exact tooltip text to show on the
        disabled button, per 规范 §4.
        """
        r = self.readiness
        if step is Step.SOURCE:
            return None
        if step is Step.OUTPUT:
            return None
        if step is Step.SCAN:
            if not r.data_folder_valid:
                return "请先在第①步选择一个存在的数据文件夹"
            if not r.output_folder_valid:
                return r.output_folder_reason or "输出文件夹不能位于数据文件夹之内"
            return None
        if step is Step.PARAMS:
            if r.scan_selection_count < 1:
                return "请先在第③步选择至少一个样品"
            if not r.params_valid:
                return r.params_error or "参数有误，请检查左侧参数栏"
            return None
        if step is Step.EXPORT:
            if r.batchable_selection_count < 1:
                return "请先在第③步勾选至少一个可导出的候选"
            if r.products_selected_count < 1:
                return "请至少勾选一项产物"
            if r.job_running:
                return "有作业正在运行"
            return None
        raise AssertionError(step)  # pragma: no cover - Step is exhaustive
