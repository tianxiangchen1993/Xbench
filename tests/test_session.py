"""workbench.toml Read and write —— multiple workbench preserve both (standard §8)."""

from __future__ import annotations

from xbench_core.session import load_workbench, save_workbench


class TestLoadMissing:
    def test_returns_empty_dict_when_nothing_saved_yet(self, tmp_path):
        assert load_workbench("xas", base_dir=tmp_path) == {}

    def test_survives_a_corrupt_file(self, tmp_path):
        (tmp_path / "workbench.toml").write_text("not [ valid toml", encoding="utf-8")
        assert load_workbench("xas", base_dir=tmp_path) == {}


class TestRoundTrip:
    def test_saves_and_reloads_scalars(self, tmp_path):
        save_workbench(
            "xas",
            {
                "data_folder": r"C:\ExampleBatch\XAS",
                "auto_open_output": True,
                "dpi": 300,
                "recent_folders": [r"C:\a", r"C:\b"],
            },
            base_dir=tmp_path,
        )
        loaded = load_workbench("xas", base_dir=tmp_path)
        assert loaded["data_folder"] == r"C:\ExampleBatch\XAS"
        assert loaded["auto_open_output"] is True
        assert loaded["dpi"] == 300
        assert loaded["recent_folders"] == [r"C:\a", r"C:\b"]

    def test_two_workbenches_do_not_clobber_each_other(self, tmp_path):
        save_workbench("xas", {"data_folder": "A"}, base_dir=tmp_path)
        save_workbench("xrd", {"data_folder": "B"}, base_dir=tmp_path)
        assert load_workbench("xas", base_dir=tmp_path)["data_folder"] == "A"
        assert load_workbench("xrd", base_dir=tmp_path)["data_folder"] == "B"

    def test_saving_one_workbench_again_does_not_touch_the_other(self, tmp_path):
        save_workbench("xas", {"data_folder": "A"}, base_dir=tmp_path)
        save_workbench("xrd", {"data_folder": "B"}, base_dir=tmp_path)
        save_workbench("xas", {"data_folder": "A2"}, base_dir=tmp_path)
        assert load_workbench("xas", base_dir=tmp_path)["data_folder"] == "A2"
        assert load_workbench("xrd", base_dir=tmp_path)["data_folder"] == "B"

    def test_special_characters_round_trip(self, tmp_path):
        tricky = r'C:\path with "quotes" and \backslash\es'
        save_workbench("xas", {"data_folder": tricky}, base_dir=tmp_path)
        assert load_workbench("xas", base_dir=tmp_path)["data_folder"] == tricky
