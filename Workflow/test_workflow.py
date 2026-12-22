"""Run with: python -m pytest Workflow   (no Origin or Windows needed)."""
import csv
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyse as steps
import make_demo_data
import origin_steps
import run_workflow
from origin_powerpoint import Asset


@pytest.fixture
def demo(tmp_path):
    return make_demo_data.make(tmp_path / "raw data")


def one(tmp_path, name, text, **settings):
    (tmp_path / name).write_text(text)
    return steps.clean(steps.read_curve(tmp_path / name, tmp_path, {**steps.DEFAULTS, **settings}), {**steps.DEFAULTS, **settings})


def test_whole_folder_and_raw_files_untouched(demo, tmp_path):
    before = {p: p.read_bytes() for p in demo.rglob("*") if p.is_file()}
    out = tmp_path / "out"
    assert run_workflow.main([str(demo), "--output", str(out), "--no-origin"]) == 0
    assert before == {p: p.read_bytes() for p in demo.rglob("*") if p.is_file()}
    log = {r["file"]: r for r in csv.DictReader((out / "cleaning_log.csv").open(encoding="utf-8-sig"))}
    assert "decimal commas" in log["xrd/decimal_comma.xye"]["check"]
    assert "removed 1 rows with NaN" in log["xrd/SampleB.xye"]["changed"]
    assert "x = 25" in log["xrd/SampleB.xye"]["check"]
    assert log["xas/Oxide.nor"]["changed"] == "sorted by x"
    assert len(log) == len(before)                          # every raw file is accounted for
    assert run_workflow.main([str(demo), "--output", str(tmp_path / "o2"), "--no-origin"]) == 0


def test_known_answers(demo):
    curves, *_ = steps.process(demo, dict(steps.DEFAULTS))
    found = {(c.source, q): v for c in curves for q, v, _ in c.metrics}
    for n, position in enumerate((28.4, 47.3, 56.1), 1):
        assert found["xrd/SampleA.xye", f"Peak {n} position"] == pytest.approx(position, abs=0.05)
        assert found["xrd/SampleA.xye", f"Peak {n} FWHM"] == pytest.approx(0.35, abs=0.04)
    assert found["xrd/SampleB.xye", "Peak 1 position"] == pytest.approx(28.65, abs=0.05)     # not the spike at 25
    fit = next(c for c in curves if c.source.endswith("SampleA_curve.fgr"))
    assert found[fit.source, "Rw (unweighted, recomputed)"] == pytest.approx(
        np.sqrt(np.sum((fit.y - fit.calc) ** 2) / np.sum(fit.y ** 2)))
    refined = next(c for c in curves if "refined" in c.source)
    assert refined.is_fit and refined.sigma is None


def test_known_spectra(demo):
    curves, skipped, figures, _ = steps.process(demo, dict(steps.DEFAULTS))
    found = {(c.source, q): v for c in curves for q, v, _ in c.metrics}
    sections = {c.source: c.section for c in curves}
    assert [sections[s] for s in ("uvvis/Dye.txt", "xps/C1s.vms", "ftir/Film.jdx", "raman/Silicon.txt",
                                  "nmr/Carbon.txt", "epr/Radical.txt")] == list(steps.NEW_SECTIONS)
    assert found["uvvis/Dye.txt", "Band 1 position"] == pytest.approx(420, abs=1)
    assert found["uvvis/Dye.txt", "Band 2 position"] == pytest.approx(610, abs=1)
    assert found["xps/C1s.vms", "Energy of the maximum"] == pytest.approx(284.8, abs=0.1)
    assert found["xps/C1s.vms", "FWHM estimate at the maximum"] == pytest.approx(1.2, abs=0.15)
    assert found["ftir/Film.jdx", "Band 1 position"] == pytest.approx(1650, abs=2)
    assert found["ftir/Film.jdx", "Band 2 position"] == pytest.approx(2920, abs=2)
    assert found["raman/Silicon.txt", "Band 1 position"] == pytest.approx(520.7, abs=1)
    assert found["nmr/Carbon.txt", "Peak 1 position"] == pytest.approx(128, abs=0.1)
    assert found["nmr/Carbon.txt", "Peak 2 position"] == pytest.approx(30, abs=0.1)
    assert found["epr/Radical.txt", "Zero crossing"] == pytest.approx(340, abs=0.02)
    assert found["epr/Radical.txt", "Peak-to-peak width"] == pytest.approx(0.8, abs=0.05)
    reversed_axes = {f.section for f in figures if f.x_reversed}
    assert reversed_axes == {"XPS", "FTIR", "Solid-state NMR"}
    assert all(f.x_range[0] < f.x_range[1] and f.x_range[2] > 0 for f in figures)


@pytest.mark.parametrize("keeps_order", [True, False])
def test_reversed_axis_in_origin(demo, keeps_order):
    figure = next(f for f in steps.process(demo, dict(steps.DEFAULTS))[2] if f.x_reversed)
    op = Origin()
    if not keeps_order:                      # an Origin that puts the limits back in ascending order
        def ascending(self, begin, end, step):
            self.axis("x").limits = (min(begin, end), max(begin, end), step)
        original, Layer.set_xlim = Layer.set_xlim, ascending
    try:
        layer = origin_steps.draw(op, figure, op.new_book("w"))[0]
    finally:
        if not keeps_order:
            Layer.set_xlim = original
    assert ("layer.x.reverse=1" in layer.commands) is not keeps_order
    if keeps_order:
        assert layer.axes["x"].limits == (figure.x_range[1], figure.x_range[0], figure.x_range[2])


def test_settings_and_unused_files(tmp_path):
    (tmp_path / "a.txt").write_text("\n".join(f"{x} {x * x}" for x in range(1, 9)))
    (tmp_path / "script.py").write_text("print(1)\n")
    (tmp_path / "picture.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    (tmp_path / "gamry.dta").write_text("EXPLAIN\nTAG\tCV\n")
    config = {**steps.DEFAULTS, "file_types": {"a.*": "raman"}}
    curves, skipped, *_ = steps.process(tmp_path, config)
    assert [(c.source, c.section) for c in curves] == [("a.txt", "Raman")]
    assert [s for s, _ in skipped] == ["gamry.dta"] and "potentiostat" in skipped[0][1]
    settings = tmp_path / "bad.json"
    settings.write_text('{"file_types": {"*": "nir"}}')
    with pytest.raises(ValueError, match="file_types"):
        steps.load_config(settings)


def test_cleaning_rules(tmp_path):
    curve = one(tmp_path, "a.xye", "3 30 3\n1 10 1\n2 20 3\n2 22 4\n4 40 4\n")
    assert curve.x.tolist() == [1, 2, 3, 4] and curve.y[1] == 21 and curve.sigma[1] == 2.5
    curve = one(tmp_path, "b.gr", "1 0\n2 4\n3 2\n4 0\n", crop={"gr": [1, 3]}, normalize={"gr": "max"})
    assert curve.y.tolist() == [0, 1, .5]
    x = np.arange(50.0)
    y = np.sin(x / 5) + 0.01 * np.cos(17 * x)
    y[20] += 9
    text = "\n".join(f"{a} {b}" for a, b in zip(x, y))
    assert one(tmp_path, "c.gr", text).x.size == 50                       # flagged, kept
    assert 20 not in one(tmp_path, "d.gr", text, spikes="remove").x
    # A sharp but real peak (three points wide) is not a spike.
    assert not steps.spike_mask(np.array([0, .1, 0, .1, 0, 5, 9, 5, 0, .1, 0, .1, 0])).any()


def test_offset_misfit_stays_visible():
    curve = SimpleNamespace(y=np.array([1., 2, 1]), calc=np.array([1., 1, 1]), residual=np.array([0., 1, 0]))
    shifted = steps.shifted_residual(curve)
    assert np.ptp(shifted) == 1 and shifted.max() < 1


def test_same_name_in_two_folders_and_many_curves(tmp_path):
    for i in range(8):
        (tmp_path / f"run{i}").mkdir()
        (tmp_path / f"run{i}" / "NiO.xye").write_text("\n".join(f"{x} {x + i} 1" for x in range(1, 9)))
    curves, skipped, figures, panels = steps.process(tmp_path, dict(steps.DEFAULTS))
    assert not skipped and sum(len(f.curves) for f in figures) == 8 and len(figures) == 2 and len(panels) == 1
    assert len({c.label for c in curves}) == 8


# ---- a stand-in for Origin: records what it is given ------------------------

class Page(list):
    def __init__(self, name, layers):
        super().__init__(layers)
        self.name, self.lname = name, ""

    def save_fig(self, path, type, width):
        from PIL import Image
        Image.new("RGBA", (160, 122), "white").save(path)
        return path


class Layer:
    def __init__(self):
        self.plots, self.commands, self.axes, self.legend = [], [], {}, None

    def add_plot(self, sheet, y, x, type):
        assert len(sheet.columns[y][0]) == len(sheet.columns[x][0])
        plot = SimpleNamespace(source=(sheet, y, x), type=type, set_float=lambda *a: None)
        self.plots.append(plot)
        return plot

    def axis(self, name):
        return self.axes.setdefault(name, SimpleNamespace(title=""))

    def set_xlim(self, begin, end, step):
        self.xlim = (min(begin, end), max(begin, end), step)
        self.axis("x").limits = (begin, end, step)

    def set_ylim(self, *limits):
        self.ylim = limits

    def lt_exec(self, command):
        self.commands.append(command)

    def label(self, name):
        self.legend = SimpleNamespace(text="", set_float=lambda *a: None, set_int=lambda *a: None)
        return self.legend


class Sheet:
    def __init__(self):
        self.columns, self.lname = {}, ""

    def from_list(self, column, values, lname="", units="", comments="", axis=""):
        assert isinstance(values, list) and all(isinstance(v, float) for v in values)
        self.columns[column] = (values, lname, axis)


class Book(list):
    def add_sheet(self):
        self.append(Sheet())
        return self[-1]


class Origin:
    version, merge = 9.8, "labels"      # merge: "labels", "plain" (no label options) or "none"

    def __init__(self):
        self.graphs, self.books, self.closed, self.po = [], [], False, True
        self.project = SimpleNamespace(pages=lambda kind: iter(self.graphs))

    def set_show(self, visible): ...
    def org_ver(self): return self.version
    def new(self): self.graphs.clear()
    def pages(self, kind): return iter([self.new_book("w")])

    def new_book(self, kind, lname=""):
        self.books.append(Book([Sheet()]))
        return self.books[-1]

    def new_graph(self, lname, template):
        self.graphs.append(Page(f"Graph{len(self.graphs)}", [Layer()]))
        return self.graphs[-1]

    def lt_exec(self, command):
        assert command.startswith("merge_graph")
        if self.merge == "none" or (self.merge == "plain" and "labeltext" in command):
            return
        names = command.split("graphs:=")[1].split(" keep")[0].split("+char(10)$+")
        self.graphs.append(Page("Merged", [Layer() for _ in names]))

    def save(self, path):
        Path(path).write_bytes(b"project")
        return True

    def exit(self):
        self.closed = True


def test_origin_graphs_and_presentation(demo, tmp_path):
    curves, skipped, figures, panels = steps.process(demo, dict(steps.DEFAULTS))
    op = Origin()
    project = origin_steps.build_project(figures, panels, tmp_path / "x.opju", tmp_path / "img", lambda t: None, op)
    assert project.read_bytes() == b"project" and op.closed and not list(tmp_path.glob(".partial*"))
    names = [g.name for g in op.graphs]
    assert names == [f.origin_name for f in figures] + [p.origin_name for p in panels]
    assert all(n.isalnum() and n[0].isalpha() and len(n) <= 13 for n in names)     # Origin's short-name rule
    for figure, page in zip(figures, op.graphs):
        assert len(page[0].plots) == len(figure.series)
        for item, plot in zip(figure.series, page[0].plots):
            sheet, y, x = plot.source
            assert np.array_equal(sheet.columns[x][0], figure.arrays(item)[0])
            assert np.array_equal(sheet.columns[y][0], figure.arrays(item)[1])
        assert page[0].xlim == figure.x_range and "⁻" not in page[0].axes["y"].title

    image = next((tmp_path / "img").glob("*.png")).read_bytes()
    assets = {x.graph_id: Asset(bytes.fromhex("d0cf11e0a1b11ae1") + x.graph_id.encode() * 99, image, 1.3, "Origin50.Graph")
              for x in [*figures, *panels]}
    deck = origin_steps.build_deck("Demo", tmp_path / "x.pptx", curves, skipped, figures, panels, assets)
    with pytest.raises(FileExistsError):
        origin_steps.build_deck("Demo", deck, curves, skipped, figures, panels, assets)
    from pptx import Presentation
    assert len(Presentation(deck).slides) == 1 + 2 + 1 + len(figures) + len(panels)
    broken = {**assets, figures[0].graph_id: assets[figures[1].graph_id]}
    with pytest.raises(ValueError):
        origin_steps.check_deck(deck, {4: figures[0]}, broken)


@pytest.mark.parametrize("merge, pages", [("plain", 2), ("none", 0)])
def test_origin_without_some_merge_options(demo, tmp_path, merge, pages):
    curves, skipped, figures, panels = steps.process(demo, dict(steps.DEFAULTS))
    op, said = Origin(), []
    op.merge = merge
    origin_steps.build_project(figures, panels, tmp_path / "x.opju", tmp_path / "img", said.append, op)
    assert len(op.graphs) == len(figures) + pages and sum("SKIPPED" in s for s in said) == 2 - pages
    image = (tmp_path / "img" / "G001.png").read_bytes()
    assets = {f.graph_id: Asset(bytes.fromhex("d0cf11e0a1b11ae1") + b"x" * 99, image, 1.3, "Origin50.Graph") for f in figures}
    assert origin_steps.build_deck("Demo", tmp_path / "x.pptx", curves, skipped, figures, panels, assets).is_file()


def test_old_origin_is_refused(demo, tmp_path):
    _, _, figures, panels = steps.process(demo, dict(steps.DEFAULTS))
    op = Origin()
    op.version = 9.7
    with pytest.raises(RuntimeError, match="2021"):
        origin_steps.build_project(figures, panels, tmp_path / "x.opju", tmp_path / "img", lambda t: None, op)
    assert op.closed


def test_failed_save_leaves_nothing_behind(demo, tmp_path):
    _, _, figures, panels = steps.process(demo, dict(steps.DEFAULTS))
    op = Origin()
    op.save = lambda path: False
    with pytest.raises(RuntimeError, match="could not save"):
        origin_steps.build_project(figures, panels, tmp_path / "x.opju", tmp_path / "img", lambda t: None, op)
    assert op.closed and not list(tmp_path.glob("*.opju"))


def test_real_example_files(tmp_path):
    root = Path(__file__).parent / "example_data"
    if not root.is_dir():
        pytest.skip("the example files come with the zip package")
    curves, skipped, *_ = steps.process(root, dict(steps.DEFAULTS))
    assert not skipped
    assert {c.section for c in curves} == set(steps.SECTIONS.values())
    found = {(c.source, q): v for c in curves for q, v, _ in c.metrics}
    assert found["epr/BDPA.DTA", "g at the zero crossing"] == pytest.approx(2.003, abs=0.003)
    assert ("epr/winepr.spc", "Field at maximum") in found       # three hyperfine lines: no single g
    assert ("epr/winepr.spc", "g at the zero crossing") not in found
    assert next(c.label for c in curves if c.section == "Solid-state NMR").endswith("(71)")


def test_unknown_files_and_doubtful_units_are_reported(tmp_path):
    (tmp_path / "a.xyz123").write_bytes(b"\x00\x01binary")
    (tmp_path / "photo.png").write_bytes(b"\x89PNG\x00")
    (tmp_path / "epr").mkdir()
    numbers = "\n".join(f"{330 + i} {(-1) ** i}" for i in range(20))
    (tmp_path / "epr" / "s.txt").write_text(numbers)
    (tmp_path / "counts.csv").write_text("Wavelength (nm),%T\n" + "\n".join(f"{400 + i},{5000 + i}" for i in range(20)))
    for name in ("same.csv", "same.txt"):
        (tmp_path / "uvvis").mkdir(exist_ok=True)
        (tmp_path / "uvvis" / name).write_text("Wavelength (nm),Abs\n" + "\n".join(f"{400 + i},{i}" for i in range(20)))
    curves, skipped, *_ = steps.process(tmp_path, dict(steps.DEFAULTS))
    assert [s for s, _ in skipped] == ["a.xyz123"]
    notes = {c.source: "; ".join(c.warnings) for c in curves}
    assert "states no units" in notes["epr/s.txt"] and "far above 100" in notes["counts.csv"]
    assert len({c.label for c in curves}) == len(curves)
