"""Six-state model + Action requirements —— standard §4 One test per row."""

from __future__ import annotations

from xbench_app.workflow.state import Step, StepState, WorkflowState


class TestBadges:
    def test_starts_not_started(self):
        state = WorkflowState()
        for step in Step:
            assert state.status(step) is StepState.NOT_STARTED

    def test_set_status_round_trips(self):
        state = WorkflowState()
        state.set_status(Step.SCAN, StepState.DONE)
        assert state.status(Step.SCAN) is StepState.DONE
        assert state.status(Step.PARAMS) is StepState.NOT_STARTED

    def test_invalidate_from_marks_only_downstream_stale(self):
        state = WorkflowState()
        for step in Step:
            state.set_status(step, StepState.DONE)

        state.invalidate_from(Step.SOURCE)

        assert state.status(Step.SOURCE) is StepState.DONE  # the step itself is untouched
        for step in (Step.OUTPUT, Step.SCAN, Step.PARAMS, Step.EXPORT):
            assert state.status(step) is StepState.STALE

    def test_invalidate_from_scan_leaves_source_and_output_alone(self):
        state = WorkflowState()
        for step in Step:
            state.set_status(step, StepState.DONE)

        state.invalidate_from(Step.SCAN)

        assert state.status(Step.SOURCE) is StepState.DONE
        assert state.status(Step.OUTPUT) is StepState.DONE
        assert state.status(Step.SCAN) is StepState.DONE
        assert state.status(Step.PARAMS) is StepState.STALE
        assert state.status(Step.EXPORT) is StepState.STALE


class TestGateSource:
    def test_always_enabled(self):
        assert WorkflowState().gate_reason(Step.SOURCE) is None


class TestGateOutput:
    def test_always_enabled(self):
        assert WorkflowState().gate_reason(Step.OUTPUT) is None


class TestGateScan:
    def test_disabled_without_data_folder(self):
        state = WorkflowState()
        reason = state.gate_reason(Step.SCAN)
        assert reason == "In Step 1, choose an existing data folder"

    def test_disabled_when_output_inside_data_folder(self):
        state = WorkflowState()
        state.readiness.data_folder_valid = True
        state.readiness.output_folder_valid = False
        reason = state.gate_reason(Step.SCAN)
        assert reason == "Output folder cannot be inside the data folder"

    def test_uses_specific_output_reason_when_given(self):
        state = WorkflowState()
        state.readiness.data_folder_valid = True
        state.readiness.output_folder_valid = False
        state.readiness.output_folder_reason = "Output directory is not writable"
        assert state.gate_reason(Step.SCAN) == "Output directory is not writable"

    def test_enabled_once_both_folders_are_valid(self):
        state = WorkflowState()
        state.readiness.data_folder_valid = True
        state.readiness.output_folder_valid = True
        assert state.gate_reason(Step.SCAN) is None


class TestGateParams:
    def test_disabled_without_a_selection(self):
        state = WorkflowState()
        reason = state.gate_reason(Step.PARAMS)
        assert reason == "In Step 3, select at least one sample"

    def test_disabled_when_params_invalid(self):
        state = WorkflowState()
        state.readiness.scan_selection_count = 1
        state.readiness.params_valid = False
        state.readiness.params_error = "k Minimum must be less than maximum"
        assert state.gate_reason(Step.PARAMS) == "k Minimum must be less than maximum"

    def test_enabled_with_selection_and_valid_params(self):
        state = WorkflowState()
        state.readiness.scan_selection_count = 1
        state.readiness.params_valid = True
        assert state.gate_reason(Step.PARAMS) is None


class TestGateExport:
    def test_disabled_without_a_batchable_selection(self):
        state = WorkflowState()
        reason = state.gate_reason(Step.EXPORT)
        assert reason == "In Step 3, select at least one exportable item"

    def test_disabled_without_a_product(self):
        state = WorkflowState()
        state.readiness.batchable_selection_count = 1
        reason = state.gate_reason(Step.EXPORT)
        assert reason == "Select at least one output"

    def test_disabled_while_a_job_is_running(self):
        state = WorkflowState()
        state.readiness.batchable_selection_count = 1
        state.readiness.products_selected_count = 1
        state.readiness.job_running = True
        assert state.gate_reason(Step.EXPORT) == "A job is running"

    def test_enabled_when_everything_is_ready(self):
        state = WorkflowState()
        state.readiness.batchable_selection_count = 1
        state.readiness.products_selected_count = 1
        assert state.gate_reason(Step.EXPORT) is None
