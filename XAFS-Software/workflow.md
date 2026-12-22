# Workflow

The rebuilt workflow is deliberately small and data-first.

1. Configure `project.data_root` and `project.output_root` in `config.yaml`.
2. Put real sample folders under the data root.
3. Run `python run_workflow.py --config config.yaml`.
4. Review the generated report and figures under the output root.

No bundled data is required or expected.
