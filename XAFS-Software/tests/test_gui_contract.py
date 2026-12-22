from __future__ import annotations

import unittest
from pathlib import Path


class GuiContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(__file__).resolve().parents[1]
        cls.app = (cls.root / "xafs_software" / "gui" / "app.py").read_text(encoding="utf-8")
        cls.settings = (cls.root / "xafs_software" / "gui" / "plot_setup.py").read_text(encoding="utf-8")
        cls.wavelet_gui = (cls.root / "xafs_software" / "gui" / "wavelet.py").read_text(encoding="utf-8")
        cls.workers = (cls.root / "xafs_software" / "gui" / "workers.py").read_text(encoding="utf-8")

    def test_brand_and_navigation_are_xafs_plotter_only(self) -> None:
        self.assertNotIn("Beamline Console", self.app)
        for label in ("Project", "WT-EXAFS", "Results", "Settings", "Logs"):
            self.assertIn('("{}", "{}"'.format(label, label), self.app)

    def test_analysis_and_report_actions_live_in_settings(self) -> None:
        self.assertIn('text="Run Analysis"', self.settings)
        self.assertIn('text="Open Report"', self.settings)
        self.assertNotIn('text="Run Analysis"', self.app)
        self.assertNotIn('text="Open Report"', self.app)

    def test_wt_has_no_view_result_action_and_uses_wt_folder(self) -> None:
        self.assertNotIn("Show in Results", self.wavelet_gui)
        self.assertIn('Path(DEFAULT_OUTPUT_ROOT) / "WT"', self.wavelet_gui)
        self.assertIn("export_images=False", self.wavelet_gui)

    def test_open_report_prefers_office_formats_before_markdown(self) -> None:
        docx = self.workers.index('base.with_suffix(".docx")')
        pptx = self.workers.index('base.with_suffix(".pptx")')
        markdown = self.workers.index("candidates.append(base)")
        self.assertLess(docx, markdown)
        self.assertLess(pptx, markdown)


if __name__ == "__main__":
    unittest.main()
