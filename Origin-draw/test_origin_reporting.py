from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import origin_worker
from origin_job_protocol import (parse_origin_job_request_json, serialize_origin_job_request,
                                 OriginJobProtocolError, parse_selection)
from origin_plot_plan import apply_range_overrides, build_graph_plans
from origin_report import check_saved_pages, merge_panel, plan_report
from origin_total_scattering import DataFormatError, _load_datasets, available_output
from origin_web_server import OriginWebService, ApiError


def sample(root: Path, path: str):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("1 2 3 1\n2 3 5 2\n3 6 9 3\n" if path.endswith("fgr")
                    else "1 2 0.2\n2 5 0.4\n3 6 0.3\n", encoding="utf-8")
    return file


def test_report_layout_is_data_driven(tmp_path):
    for i, name in enumerate(("A", "B", "AB"), 1):
        sample(tmp_path, f"{i}/{name}.xye")
        sample(tmp_path, f"fits/{i}/{name}_curve.fgr")
        for q in (15, 20, 25, 30):
            for extension in ("iq", "sq", "fq", "gr", "lorch.gr"):
                sample(tmp_path, f"{i}/{name}-qmax{q}.{extension}")
    for n in range(2, 21, 2):
        sample(tmp_path, f"fits/3/lowr_chain/A{n}/A{n}_curve.fgr")
    windows = ["1.5-5", "5-20", "5-30", "5-40", "5-10", "10-20", "10-30", "20-30"]
    for window in windows:
        sample(tmp_path, f"fits/3/segments/r{window}/r{window}_curve.fgr")
    files = _load_datasets(tmp_path, "auto", "auto")
    plans = build_graph_plans(files, {"AB": "renamed"})
    report = plan_report(plans)
    assert len(files) == 84 and len(plans) == 37
    assert len(report.slides) + 1 == 13 and sum(len(sl.objects) for sl in report.slides) == 38
    assert [(p.rows, p.cols) for p in report.panels] == [(1, 2)]*4 + [(2, 2)]*2 + [(3, 1), (2, 5), (2, 4)]
    assert [p.members[0].qmax for p in report.panels[4].parts] == [30, 25, 20, 15]
    assert [p.members[0].path.parent.name for p in report.panels[-2].parts] == [f"A{n}" for n in range(2, 21, 2)]
    assert [p.members[0].path.parent.name for p in report.panels[-1].parts] == ["r"+w for w in windows]
    assert "renamed" in report.slides[3].title
    assert {p.graph_id for p in plans} <= {p.graph_id for sl in report.slides for p in sl.objects}


class Runner:
    busy = False

    def submit(self, req, done):
        self.request = req
        done()
        return True


def test_removed_files_do_not_get_parsed_or_validated(tmp_path):
    root = tmp_path / "root"
    sample(root, "one/A.xye")
    sample(root, "two/A.iq")
    invalid = sample(root, "bad/B.sq")
    invalid.write_text("NaN 2\n")
    runner = Runner()
    web = OriginWebService(runner=runner, settings_path=tmp_path / "settings.json")
    scan = web.scan(str(root))
    assert len(scan["rows"][0]["files"]) == 2
    keep = ["one/A.xye"]
    assert web.validate({"A": "OK", "B": ""}, keep)["valid"]
    assert not web.validate({"A": "OK", "B": ""}, [*keep, "bad/B.sq"])["valid"]
    assert not web.validate({"A": "", "B": "OK"}, keep)["valid"]
    base = dict(data_dir=str(root), selected_files=keep, labels={"A": "OK", "B": ""})
    assert [g["id"] for g in web.plots(base)["graphs"]] == ["xye"]
    assert [g["id"] for g in web.plots(dict(base, selected_files=["two/A.iq"]))["graphs"]] == ["iq"]
    with pytest.raises(ApiError):
        web.plots(dict(base, selected_files=["bad/B.sq"]))
    output = tmp_path / "out.opju"
    output.with_suffix(".pptx").write_bytes(b"original")
    options = dict(base, action="export", output=str(output), preview_dir=str(tmp_path / "prev"),
                   plot_ranges={"xye": {"x": [0, 4, 1], "y": [-1, 8, 2]}}, powerpoint=True)
    web.submit(options)
    request = parse_origin_job_request_json(serialize_origin_job_request(runner.request))
    assert request == runner.request and request.selected_files == tuple(keep)
    assert dict(request.sample_labels) == {"A": "OK"}
    assert request.output_opju == tmp_path / "out_1.opju"
    assert request.powerpoint and request.compose
    assert request.plot_ranges["xye"]["y"] == (-1, 8, 2)
    for selection in ([], ["../one/A.xye"], ["unscanned.xye"], ["one/A.xye"]*2):
        with pytest.raises(ApiError):
            web.submit(dict(options, selected_files=selection))
    with pytest.raises(ApiError):
        web.submit(dict(options, plot_ranges={"iq": {"x": [0, 10, 1]}}))
    assert invalid.read_text() == "NaN 2\n"
    assert output.with_suffix(".pptx").read_bytes() == b"original"


@pytest.mark.parametrize("value", [[], [None], [1], ["a", "a"], "name", True])
def test_invalid_selection(value):
    with pytest.raises(OriginJobProtocolError):
        parse_selection(value)


def test_workbook_allowlist_and_duplicate_fits(tmp_path):
    sample(tmp_path, "1/same_curve.fgr")
    sample(tmp_path, "2/same_curve.fgr")
    assert len(build_graph_plans(_load_datasets(tmp_path, "auto", "auto"))) == 2
    assert len(_load_datasets(tmp_path, "auto", "auto", ("2/same_curve.fgr",))) == 1
    with pytest.raises(DataFormatError):
        _load_datasets(tmp_path, "auto", "auto", ("../2/same_curve.fgr",))


class Layer:
    def set_xlim(self, *args):
        self.xlim = args

    def set_ylim(self, *args):
        self.ylim = args


class Page(list):
    def __init__(self, name, size=1):
        super().__init__(Layer() for _ in range(size))
        self.name = name


def test_merged_page_limits_and_mismatch_detection(tmp_path):
    sample(tmp_path, "A.sq")
    sample(tmp_path, "A.fq")
    overrides = {"sq__A": {"x": (0.25, 31, 5)}, "fq__A": {"y": (-2, 2, 0.5)}}
    plans = apply_range_overrides(build_graph_plans(_load_datasets(tmp_path, "auto", "auto")), overrides)
    panel = plan_report(plans).panels[0]
    source = [Page(p.origin_name) for p in plans]
    for page, part in zip(source, plans):
        page[0].set_xlim(*part.x_range)
        page[0].set_ylim(*part.y_range)
    def labtalk(cmd):
        assert 'graphs:="sq_A"+char(10)$+"fq_A"' in cmd
        assert "keep:=1" in cmd and "row:=1 col:=2" in cmd
        source.append(Page("New", 2))
    session = SimpleNamespace(project=SimpleNamespace(pages=lambda _: iter(source)), lt_exec=labtalk)
    combined = merge_panel(session, panel, overrides)
    pages = {p.name: p for p in source}
    assert combined[0].xlim == (0.25, 31, 5)
    assert combined[1].ylim == (-2, 2, 0.5)
    check_saved_pages(pages, [*plans, panel], overrides)
    combined[0].xlim = (1, 2, 0.5)
    with pytest.raises(RuntimeError, match="Panel01"):
        check_saved_pages(pages, [*plans, panel], overrides)


def test_worker_preserves_project_on_ppt_failure(tmp_path, monkeypatch):
    import origin_powerpoint
    import origin_total_scattering as ots
    sample(tmp_path, "A.iq")
    runner = Runner()
    web = OriginWebService(runner=runner, settings_path=tmp_path / "settings.json")
    web.scan(str(tmp_path))
    output = tmp_path / "report.opju"
    web.submit(dict(data_dir=str(tmp_path), output=str(output), action="export",
                    preview_dir=str(tmp_path / "prev"), selected_files=["A.iq"],
                    powerpoint=True, plot_ranges={"iq": {"x": [0, 18, 2]}}))
    def export(root, path, jobid, **kwargs):
        assert kwargs["selected_files"] == ("A.iq",)
        assert kwargs["plot_ranges"]["iq"]["x"] == (0, 18, 2)
        path.write_bytes(b"OPJU")
        return SimpleNamespace(output=path)
    def fail(*args):
        raise RuntimeError("OLE error")
    monkeypatch.setattr(ots, "export_to_origin_transactionally", export)
    monkeypatch.setattr(origin_powerpoint, "export_powerpoint", fail)
    with pytest.raises(RuntimeError, match="OLE error"):
        origin_worker._export(runner.request)
    assert output.read_bytes() == b"OPJU"
    assert not output.with_suffix(".pptx").exists()


def test_empty_ppt_does_not_replace_previous_file(tmp_path):
    pytest.importorskip("pptx")
    from origin_powerpoint import build_deck
    output = tmp_path / "report.pptx"
    output.write_bytes(b"old")
    with pytest.raises(FileExistsError):
        build_deck(tmp_path, output, plan_report([]), {})
    assert output.read_bytes() == b"old"
    assert available_output(output.with_suffix(".opju"), powerpoint=True).name == "report_1.opju"
