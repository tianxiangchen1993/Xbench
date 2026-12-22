# pyright: reportMissingImports=false

import hashlib
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

import origin_graph_builder as builder
import origin_sample_labels
import origin_total_scattering as automation
from origin_total_scattering import DataKind, discover_data, read_dataset


class SimulatedNativeImportError(RuntimeError):
    pass


class FakeOriginPro(ModuleType):
    def __init__(self, *, fail_first_set_show: bool = False) -> None:
        super().__init__("originpro")
        self.po = self
        self.events: list[str] = []
        self.application_exists = False
        self.attach_calls = 0
        self.fail_first_set_show = fail_first_set_show
        self.set_show_calls = 0
        self.project = SimpleNamespace(
            pages=lambda kind: (SimpleNamespace(name="Graph_GR", lname="G(r)"),)
        )

    def __bool__(self) -> bool:
        return self.application_exists

    def _create_for(self, operation: str) -> None:
        if not self.application_exists:
            self.application_exists = True
            self.events.append(f"create:{operation}")

    def attach(self) -> None:
        self.attach_calls += 1
        raise AssertionError("production must never attach to an existing Origin")

    def set_show(self, visible: bool) -> None:
        self._create_for("set_show")
        self.set_show_calls += 1
        self.events.append(f"set_show:{visible}")
        if self.fail_first_set_show and self.set_show_calls == 1:
            raise SimulatedNativeImportError("invalid pointer")

    def new(self) -> None:
        self._create_for("new")
        self.events.append("new")

    def open(self, path: str, **kwargs) -> bool:
        self.events.append("open")
        return True

    def exit(self) -> None:
        if not self.application_exists:
            raise AssertionError("cannot exit before this worker creates Origin")
        self.events.append("exit")
        self.application_exists = False


def _fake_plan(root: Path) -> SimpleNamespace:
    return SimpleNamespace(
        graph_id="gr", kind=DataKind.GR, members=(SimpleNamespace(path=root / "sample.gr"),)
    )


def _image_module() -> ModuleType:
    return pytest.importorskip("PIL.Image")


def test_discovers_supported_files_in_reference_order(tmp_path: Path) -> None:
    # Given
    for name in (
        "sample.gr",
        "sample.xye",
        "sample.txt",
        "sample.lorch.gr",
        "sample.iq",
        "sample.sq",
        "sample.fq",
        "sample.fgr",
    ):
        (tmp_path / name).write_text("0 1\n1 2\n", encoding="utf-8")

    # When
    found = discover_data(tmp_path)

    # Then
    assert [item.path.name for item in found] == [
        "sample.xye",
        "sample.iq",
        "sample.sq",
        "sample.fq",
        "sample.gr",
        "sample.fgr",
        "sample.lorch.gr",
    ]
    assert [item.kind for item in found] == [
        DataKind.XYE,
        DataKind.IQ,
        DataKind.SQ,
        DataKind.FQ,
        DataKind.GR,
        DataKind.FGR,
        DataKind.LORCH_GR,
    ]


def test_reads_xye_error_column_and_skips_comments(tmp_path: Path) -> None:
    # Given
    source = tmp_path / "A-qmax25.xye"
    source.write_text("# header\n0 10 0.5\n; note\n1 20 0.7\n", encoding="utf-8")

    # When
    dataset = read_dataset(source)

    # Then
    assert dataset.x == (0.0, 1.0)
    assert dataset.y == (10.0, 20.0)
    assert dataset.y_error == (0.5, 0.7)
    assert dataset.qmax == 25.0


def test_reads_fgr_calc_obs_and_diff_columns(tmp_path: Path) -> None:
    # Given
    source = tmp_path / "sample.fgr"
    source.write_text("1.0 10.0 11.0 -1.0\n2.0 20.0 22.0 -2.0\n", encoding="utf-8")

    # When
    dataset = read_dataset(source)

    # Then
    assert dataset.x == (1.0, 2.0)
    assert dataset.y == (11.0, 22.0)
    assert dataset.y_calc == (10.0, 20.0)
    assert dataset.y_diff == (-1.0, -2.0)


@pytest.mark.parametrize(
    "row",
    ["1.0 10.0 11.0", "1.0 10.0 11.0 -1.0 99.0"],
)
def test_rejects_fgr_rows_without_exactly_four_columns(
    tmp_path: Path, row: str
) -> None:
    # Given
    source = tmp_path / "broken.fgr"
    source.write_text(row + "\n", encoding="utf-8")

    # When / Then
    with pytest.raises(automation.DataFormatError, match="four columns"):
        read_dataset(source)


def test_rejects_non_numeric_data(tmp_path: Path) -> None:
    # Given
    source = tmp_path / "broken.sq"
    source.write_text("# no numeric rows\n", encoding="utf-8")

    # When / Then
    with pytest.raises(ValueError, match="No valid numeric rows"):
        read_dataset(source)


def test_uses_numbered_output_when_project_exists(tmp_path: Path) -> None:
    # Given
    original = tmp_path / "result.opju"
    original.touch()

    # When
    output = automation.available_output(original)

    # Then
    assert output == tmp_path / "result_1.opju"


def test_export_to_origin_saves_without_requesting_open_after_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given
    root = tmp_path / "input"
    root.mkdir()
    (root / "sample.gr").write_text("0 1\n1 2\n", encoding="utf-8")
    output = tmp_path / "result.opju"
    build_kwargs: list[dict[str, object]] = []
    startfile_calls: list[Path] = []

    def build_project(op, root_arg, datasets, output_arg, **kwargs):
        build_kwargs.append(kwargs)
        assert output_arg == output
        output_arg.write_bytes(b"saved")
        return automation.OriginRenderArtifacts({}, {})

    originpro = ModuleType("originpro")
    monkeypatch.setattr(originpro, "set_show", lambda visible: None, raising=False)
    monkeypatch.setattr(originpro, "exit", lambda: None, raising=False)
    monkeypatch.setitem(sys.modules, "originpro", originpro)
    monkeypatch.setattr(builder, "build_origin_project", build_project)
    monkeypatch.setattr(
        automation.os,
        "startfile",
        lambda path: startfile_calls.append(Path(path)),
        raising=False,
    )

    # When
    count = automation.export_to_origin(root, output)

    # Then
    assert count == 1
    assert output.read_bytes() == b"saved"
    assert build_kwargs == [
        {
            "sample_name_overrides": None,
            "preview_dir": None,
            "save_project": True,
            "plot_ranges": None,
            "compose": True,
            "progress_callback": None,
        }
    ]
    assert startfile_calls == []


def test_export_reports_import_connect_and_build_boundaries_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given
    root = tmp_path / "input"
    root.mkdir()
    (root / "sample.gr").write_text("0 1\n1 2\n", encoding="utf-8")
    output = tmp_path / "result.opju"
    phases: list[str] = []
    originpro = ModuleType("originpro")
    monkeypatch.setattr(originpro, "set_show", lambda visible: None, raising=False)
    monkeypatch.setattr(originpro, "exit", lambda: None, raising=False)
    monkeypatch.setitem(sys.modules, "originpro", originpro)

    def build_project(op, root_arg, datasets, output_arg, **kwargs):
        progress_callback = kwargs["progress_callback"]
        progress_callback("origin_new_project", "origin_new_project started")
        progress_callback(
            "origin_build_workbooks_graphs", "origin_build_workbooks_graphs started"
        )
        progress_callback("origin_save", "origin_save started")
        return automation.OriginRenderArtifacts({}, {})

    monkeypatch.setattr(builder, "build_origin_project", build_project)

    # When
    count = automation.export_to_origin(
        root, output, progress_callback=lambda phase, message: phases.append(phase)
    )

    # Then
    assert count == 1
    assert phases == [
        "originpro_import",
        "originpro_imported",
        "origin_connect",
        "origin_new_project",
        "origin_build_workbooks_graphs",
        "origin_save",
    ]


def test_preview_import_failure_leaves_import_boundary_as_last_phase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given
    phases: list[str] = []
    monkeypatch.delitem(sys.modules, "originpro", raising=False)
    real_import = __import__

    def fail_originpro_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "originpro":
            raise SimulatedNativeImportError("simulated native import crash")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr("builtins.__import__", fail_originpro_import)

    # When / Then
    with pytest.raises(RuntimeError, match="simulated native import crash"):
        automation.preview_origin_graphs(
            tmp_path,
            tmp_path / "preview",
            progress_callback=lambda phase, message: phases.append(phase),
        )
    assert phases == ["originpro_import"]


def test_transactional_export_publishes_unique_final_without_overwriting_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given
    root = tmp_path / "input"
    root.mkdir()
    requested = tmp_path / "result.opju"
    requested.write_bytes(b"old project")
    saved_paths: list[Path] = []

    def save_to_partial(root_arg: Path, output: Path, **kwargs) -> int:
        saved_paths.append(output)
        output.write_bytes(b"new project")
        return 3

    monkeypatch.setattr(automation, "export_to_origin", save_to_partial)

    # When
    result = automation.export_to_origin_transactionally(root, requested, "job-1")

    # Then
    assert result.count == 3
    assert result.output == tmp_path / "result_1.opju"
    assert requested.read_bytes() == b"old project"
    assert result.output.read_bytes() == b"new project"
    assert saved_paths == [tmp_path / ".partial-job-1.opju"]
    assert not list(tmp_path.glob(".partial-job-1*.opju"))


def test_transactional_export_cleans_partial_and_preserves_old_hash_when_save_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given
    root = tmp_path / "input"
    root.mkdir()
    requested = tmp_path / "result.opju"
    requested.write_bytes(b"old project")
    old_hash = hashlib.sha256(requested.read_bytes()).hexdigest()

    def failing_save(root_arg: Path, output: Path, **kwargs) -> int:
        output.write_bytes(b"incomplete")
        raise automation.OriginSaveError(output)

    monkeypatch.setattr(automation, "export_to_origin", failing_save)

    # When / Then
    with pytest.raises(automation.OriginSaveError):
        automation.export_to_origin_transactionally(root, requested, "job-1")
    assert hashlib.sha256(requested.read_bytes()).hexdigest() == old_hash
    assert not (tmp_path / "result_1.opju").exists()
    assert not list(tmp_path.glob(".partial-job-1*.opju"))


def test_transactional_export_propagates_callback_error_and_cleans_partial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given
    callback_error = RuntimeError("progress sink failed")

    def save_to_partial(root_arg: Path, output: Path, **kwargs) -> int:
        output.write_bytes(b"partial project")
        kwargs["progress_callback"]("origin_save", "origin_save started")
        return 1

    def fail_progress(phase: str, message: str) -> None:
        raise callback_error

    monkeypatch.setattr(automation, "export_to_origin", save_to_partial)

    # When / Then
    with pytest.raises(RuntimeError) as raised:
        automation.export_to_origin_transactionally(
            tmp_path,
            tmp_path / "result.opju",
            "job-1",
            progress_callback=fail_progress,
        )
    assert raised.value is callback_error
    assert not list(tmp_path.glob(".partial-job-1*.opju"))


def test_transactional_export_rejects_empty_job_id_before_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given
    calls: list[Path] = []

    def save_to_partial(root_arg: Path, output: Path, **kwargs) -> int:
        calls.append(output)
        output.write_bytes(b"unexpected")
        return 1

    monkeypatch.setattr(automation, "export_to_origin", save_to_partial)

    # When / Then
    with pytest.raises(ValueError, match="job_id"):
        automation.export_to_origin_transactionally(tmp_path, tmp_path / "result.opju", "")
    assert calls == []
    assert not list(tmp_path.glob("*.opju"))


def test_replace_with_retry_waits_for_locked_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Given
    source = tmp_path / "partial.opju"
    target = tmp_path / "final.opju"
    source.write_bytes(b"data")
    real_replace = automation.os.replace
    attempts: list[int] = []

    def flaky_replace(src: Path, dst: Path) -> None:
        attempts.append(1)
        if len(attempts) < 3:
            raise PermissionError(32, "in use")
        real_replace(src, dst)

    monkeypatch.setattr(automation.os, "replace", flaky_replace)
    monkeypatch.setattr(automation.time, "sleep", lambda _seconds: None)

    # When
    automation._replace_with_retry(source, target)

    # Then
    assert len(attempts) == 3
    assert target.read_bytes() == b"data"
    assert not source.exists()


def test_new_origin_project_reuses_default_workbook() -> None:
    # Given
    class DefaultBook:
        pass

    class OriginSession:
        new_called = False
        default_book = DefaultBook()

        def new(self) -> None:
            self.new_called = True

        def pages(self, kind: str):
            assert kind == "w"
            yield self.default_book

    session = OriginSession()

    # When
    book = automation._new_origin_project(session)

    # Then
    assert session.new_called
    assert book is session.default_book


def test_extracts_qmax_preferring_physical_range_from_labels() -> None:
    # Given
    labels = ("FePtO260qmax4", "FePtO-260-qmax30")

    # When
    qmax = automation._extract_qmax(*labels)

    # Then
    assert qmax == 30.0


def test_extracts_sample_name_by_removing_qmax_and_fit_tokens() -> None:
    # Given
    label = "FePtO-320-qmax20_x-ray_pdf_fit"

    # When
    sample = automation._extract_sample_name(label)

    # Then
    assert sample == "FePtO-320"


def test_parse_sample_name_overrides_supports_comments_and_blank_lines() -> None:
    # Given
    text = "# comment\nFePtO-260=Sample A\n\nFePtO-290=Sample B\n"

    # When
    parsed = automation.parse_sample_name_overrides(text)

    # Then
    assert parsed == {"FePtO-260": "Sample A", "FePtO-290": "Sample B"}


def test_display_sample_name_prefers_override_by_raw_or_base_name() -> None:
    # Given
    overrides = {"FePtO-260": "Sample Alpha", "FePtO-290-qmax30": "Sample Beta"}

    # When
    by_base = automation._display_sample_name("FePtO-260-qmax25", overrides)
    by_raw = automation._display_sample_name("FePtO-290-qmax30", overrides)

    # Then
    assert by_base == "Sample Alpha"
    assert by_raw == "Sample Beta"


def test_sample_name_compatibility_functions_forward_to_label_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given
    calls: list[tuple[str, tuple[str, ...]]] = []

    def extract(*labels: str) -> str:
        calls.append(("extract", labels))
        return "Base From Module"

    def display(raw_name: str, overrides: dict[str, str] | None = None) -> str:
        assert overrides == {"Base From Module": "Display From Module"}
        calls.append(("display", (raw_name,)))
        return "Display From Module"

    monkeypatch.setattr(origin_sample_labels, "extract_sample_base_name", extract)
    monkeypatch.setattr(origin_sample_labels, "default_display_sample_name", display)

    # When
    base = automation._extract_sample_name("raw-qmax20")
    display_name = automation._display_sample_name(
        "raw-qmax20",
        {"Base From Module": "Display From Module"},
    )

    # Then
    assert base == "Base From Module"
    assert display_name == "Display From Module"
    assert calls == [
        ("extract", ("raw-qmax20",)),
        ("display", ("raw-qmax20",)),
    ]


def test_compare_png_files_reports_exact_match(tmp_path: Path) -> None:
    # Given
    image = _image_module()
    preview = tmp_path / "preview.png"
    exported = tmp_path / "exported.png"
    image.new("RGBA", (4, 4), (255, 0, 0, 255)).save(preview)
    image.new("RGBA", (4, 4), (255, 0, 0, 255)).save(exported)

    # When
    result = automation._compare_png_files(preview, exported, tmp_path / "diff.png")

    # Then
    assert result.matches is True
    assert result.differing_pixels == 0
    assert result.max_channel_difference == 0
    assert result.diff_path is None


def test_compare_png_files_reports_diff_image(tmp_path: Path) -> None:
    # Given
    image = _image_module()
    preview = tmp_path / "preview.png"
    exported = tmp_path / "exported.png"
    diff = tmp_path / "diff.png"
    image.new("RGBA", (4, 4), (255, 0, 0, 255)).save(preview)
    image.new("RGBA", (4, 4), (0, 0, 255, 255)).save(exported)

    # When
    result = automation._compare_png_files(preview, exported, diff)

    # Then
    assert result.matches is False
    assert result.differing_pixels == 16
    assert result.max_channel_difference > 0
    assert result.diff_path == diff
    assert diff.exists()


@pytest.mark.parametrize("non_finite", ["nan", "inf", "-inf"])
def test_read_dataset_rejects_non_finite_values(
    tmp_path: Path, non_finite: str
) -> None:
    # Given
    source = tmp_path / "sample.gr"
    source.write_text(f"0 1\n1 {non_finite}\n", encoding="utf-8")

    # When / Then
    with pytest.raises(automation.DataFormatError, match="non-finite"):
        read_dataset(source)


def test_export_graph_png_composites_transparency_onto_white(
    tmp_path: Path,
) -> None:
    # Given
    image = _image_module()

    class Graph:
        def save_fig(self, path: str, **kwargs) -> str:
            output_image = image.new("RGBA", (2, 1), (0, 0, 0, 0))
            output_image.putpixel((1, 0), (255, 0, 0, 255))
            output_image.save(path)
            return path

    # When
    output = builder.export_graph_png(Graph(), tmp_path, "gr")

    # Then
    assert output is not None
    with image.open(output) as output_image:
        assert output_image.mode == "RGB"
        assert output_image.getpixel((0, 0)) == (255, 255, 255)
        assert output_image.getpixel((1, 0)) == (255, 0, 0)


def test_pep723_omits_table_reverse_import_dependencies() -> None:
    # Given
    entrypoints = (
        Path(automation.__file__),
        Path(__file__).with_name("origin_total_scattering_gui.py"),
    )
    blocked_dependencies = ('"pan' + 'das>=', '"py' + 'arrow>=')

    # When / Then
    for entrypoint in entrypoints:
        source = entrypoint.read_text(encoding="utf-8")
        for dependency in blocked_dependencies:
            assert dependency not in source


def test_parser_exposes_generation_options_without_opju_reverse_import() -> None:
    # Given
    help_text = automation._parser().format_help()

    # When / Then
    assert "--output" in help_text
    assert "--scan-only" in help_text
    assert "--xye-axis" in help_text
    assert "--xye-layout" in help_text
    assert "--import-" + "opju" not in help_text
    assert "--opju-" + "output" not in help_text
    assert "--opju-" + "export" not in help_text
    assert "--opju-" + "outdir" not in help_text
    assert "--" + "canonicalize" not in help_text


def test_verify_preview_reopens_isolated_project_before_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given
    image = _image_module()
    root = tmp_path / "input"
    root.mkdir()
    (root / "sample.gr").write_text("0 1\n1 2\n", encoding="utf-8")
    formal_output = tmp_path / "formal.opju"
    formal_output.write_text("keep", encoding="utf-8")
    verify_dir = tmp_path / "verify"
    built_outputs: list[Path] = []
    opened: list[Path] = []
    exits: list[str] = []
    visibility: list[bool] = []
    project_events: list[str] = []
    phases: list[str] = []

    def build_project(op, root, datasets, output, **kwargs):
        assert output is not None
        progress_callback = kwargs["progress_callback"]
        progress_callback("origin_new_project", "origin_new_project started")
        progress_callback(
            "origin_build_workbooks_graphs", "origin_build_workbooks_graphs started"
        )
        progress_callback("origin_render_preview", "origin_render_preview started")
        progress_callback("origin_save", "origin_save started")
        built_outputs.append(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("verification", encoding="utf-8")
        preview = kwargs["preview_dir"] / "gr.png"
        preview.parent.mkdir(parents=True, exist_ok=True)
        image.new("RGB", (2, 2), "white").save(preview)
        return automation.OriginRenderArtifacts({"gr": preview}, {}, page_names={"Graph_GR": "gr"}, plans=[_fake_plan(root)])

    def export_graph(graph, out_dir: Path, kind: DataKind) -> Path:
        output = out_dir / "gr.png"
        output.parent.mkdir(parents=True, exist_ok=True)
        image.new("RGB", (2, 2), "white").save(output)
        return output

    originpro = ModuleType("originpro")
    monkeypatch.setattr(
        originpro,
        "set_show",
        lambda visible: visibility.append(visible),
        raising=False,
    )
    monkeypatch.setattr(
        originpro,
        "open",
        lambda path, **kwargs: project_events.append("open")
        or opened.append(Path(path))
        or True,
        raising=False,
    )
    monkeypatch.setattr(
        originpro,
        "new",
        lambda: project_events.append("new"),
        raising=False,
    )
    monkeypatch.setattr(
        originpro,
        "project",
        SimpleNamespace(
            pages=lambda kind: (SimpleNamespace(name="Graph_GR", lname="G(r)"),)
        ),
        raising=False,
    )
    monkeypatch.setattr(originpro, "exit", lambda: exits.append("exit"), raising=False)
    monkeypatch.setitem(sys.modules, "originpro", originpro)
    monkeypatch.setattr(builder, "build_origin_project", build_project)
    monkeypatch.setattr(builder, "export_graph_png", export_graph)

    # When
    results = automation.verify_preview_matches_export(
        root,
        formal_output,
        verify_dir,
        progress_callback=lambda phase, message: phases.append(phase),
    )

    # Then
    assert formal_output.read_text(encoding="utf-8") == "keep"
    assert len(built_outputs) == 1
    assert built_outputs[0].parent == verify_dir
    assert built_outputs[0] != formal_output
    assert opened == [built_outputs[0].resolve()]
    assert project_events == ["new", "open"]
    assert visibility == [False, False]
    assert exits == ["exit"]
    assert results["gr"].matches is True
    assert phases == [
        "originpro_import",
        "originpro_imported",
        "origin_connect",
        "origin_new_project",
        "origin_build_workbooks_graphs",
        "origin_render_preview",
        "origin_save",
        "origin_verify_connect",
        "origin_verify_new_project",
        "origin_verify_open_project",
        "origin_verify_render_export",
        "origin_render_start",
        "origin_render_done",
    ]


@pytest.mark.parametrize("page_label", [None, "Unknown graph"])
def test_verify_preview_rejects_empty_or_unrecognized_reopened_graphs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, page_label: str | None
) -> None:
    # Given
    image = _image_module()
    root = tmp_path / "input"
    root.mkdir()
    (root / "sample.gr").write_text("0 1\n1 2\n", encoding="utf-8")
    preview = tmp_path / "preview.png"
    image.new("RGB", (2, 2), "white").save(preview)
    pages = () if page_label is None else (SimpleNamespace(name="Graph", lname=page_label),)
    exits: list[str] = []

    def build_project(op, root, datasets, output, **kwargs):
        assert output is not None
        output.parent.mkdir(parents=True, exist_ok=True)
        output.touch()
        return automation.OriginRenderArtifacts({"gr": preview}, {}, page_names={"Graph_GR": "gr"}, plans=[_fake_plan(root)])

    originpro = ModuleType("originpro")
    monkeypatch.setattr(originpro, "set_show", lambda visible: None, raising=False)
    monkeypatch.setattr(originpro, "new", lambda: None, raising=False)
    monkeypatch.setattr(originpro, "open", lambda path, **kwargs: True, raising=False)
    monkeypatch.setattr(
        originpro,
        "project",
        SimpleNamespace(pages=lambda kind: pages),
        raising=False,
    )
    monkeypatch.setattr(originpro, "exit", lambda: exits.append("exit"), raising=False)
    monkeypatch.setitem(sys.modules, "originpro", originpro)
    monkeypatch.setattr(builder, "build_origin_project", build_project)

    # When / Then
    with pytest.raises(automation.DataFormatError):
        automation.verify_preview_matches_export(
            root, tmp_path / "formal.opju", tmp_path / "verify"
        )
    assert exits == ["exit"]


def test_verify_preview_exits_when_reopen_initialization_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given
    root = tmp_path / "input"
    root.mkdir()
    (root / "sample.gr").write_text("0 1\n1 2\n", encoding="utf-8")
    set_show_calls: list[bool] = []
    exits: list[str] = []
    attach_calls: list[str] = []

    def set_show(visible: bool) -> None:
        set_show_calls.append(visible)
        if len(set_show_calls) >= 2:
            raise automation.DataFormatError(tmp_path, "reopen initialization failed")

    def build_project(op, root, datasets, output, **kwargs):
        return automation.OriginRenderArtifacts({}, {})

    originpro = ModuleType("originpro")
    monkeypatch.setattr(originpro, "set_show", set_show, raising=False)
    monkeypatch.setattr(originpro, "attach", lambda: attach_calls.append("attach"), raising=False)
    monkeypatch.setattr(originpro, "new", lambda: None, raising=False)
    monkeypatch.setattr(originpro, "open", lambda path, **kwargs: False, raising=False)
    monkeypatch.setattr(originpro, "exit", lambda: exits.append("exit"), raising=False)
    monkeypatch.setitem(sys.modules, "originpro", originpro)
    monkeypatch.setattr(builder, "build_origin_project", build_project)

    # When / Then
    with pytest.raises(automation.DataFormatError, match="Origin Cannot reopen verification project"):
        automation.verify_preview_matches_export(
            root, tmp_path / "formal.opju", tmp_path / "verify"
        )
    assert exits == ["exit", "exit"]
    assert attach_calls == []


def test_ensure_origin_visibility_recreates_owned_application_without_attach() -> None:
    # Given
    originpro = FakeOriginPro(fail_first_set_show=True)
    session = automation._OwnedOriginApplication(originpro)

    # When
    automation._ensure_origin_visibility(session, False)

    # Then
    assert originpro.attach_calls == 0
    assert originpro.events == [
        "create:set_show",
        "set_show:False",
        "exit",
        "create:set_show",
        "set_show:False",
    ]


def test_uncreated_origin_application_is_not_exited() -> None:
    # Given
    originpro = FakeOriginPro()
    session = automation._OwnedOriginApplication(originpro)

    # When
    session.close()

    # Then
    assert originpro.events == []
    assert originpro.attach_calls == 0


def test_production_source_has_no_attach_call() -> None:
    # Given
    source = Path(automation.__file__).read_text(encoding="utf-8")

    # When / Then
    assert ".attach(" not in source
    assert "_safe_origin_attach" not in source
    assert "ApplicationSI" not in source


@pytest.mark.parametrize("action", ["preview", "export", "verify"])
def test_origin_entrypoints_share_owned_lazy_lifecycle_without_attach(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    # Given
    image = _image_module()
    root = tmp_path / "input"
    root.mkdir()
    (root / "sample.gr").write_text("0 1\n1 2\n", encoding="utf-8")
    originpro = FakeOriginPro()
    monkeypatch.setitem(sys.modules, "originpro", originpro)

    def build_project(op, root, datasets, output, **kwargs):
        op.new()
        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text("project", encoding="utf-8")
        preview_dir = kwargs["preview_dir"]
        previews: dict[str, Path] = {}
        if preview_dir is not None:
            preview = preview_dir / "gr.png"
            preview.parent.mkdir(parents=True, exist_ok=True)
            image.new("RGB", (2, 2), "white").save(preview)
            previews["gr"] = preview
        return automation.OriginRenderArtifacts(
            previews, {}, page_names={"Graph_GR": "gr"}, plans=[_fake_plan(root)]
        )

    def export_graph(graph, out_dir: Path, kind: DataKind) -> Path:
        output = out_dir / "gr.png"
        output.parent.mkdir(parents=True, exist_ok=True)
        image.new("RGB", (2, 2), "white").save(output)
        return output

    monkeypatch.setattr(builder, "build_origin_project", build_project)
    monkeypatch.setattr(builder, "export_graph_png", export_graph)

    # When
    if action == "preview":
        automation.preview_origin_graphs(root, tmp_path / "preview")
    elif action == "export":
        automation.export_to_origin(root, tmp_path / "result.opju")
    else:
        automation.verify_preview_matches_export(
            root, tmp_path / "formal.opju", tmp_path / "verify"
        )

    # Then
    assert originpro.attach_calls == 0
    assert originpro.application_exists is False
    expected = ["create:set_show", "set_show:False", "new"]
    if action == "verify":
        expected.extend(["set_show:False", "new", "open"])
    expected.append("exit")
    assert originpro.events == expected
