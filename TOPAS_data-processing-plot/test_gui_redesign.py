from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton, QStackedWidget

from topas_multiphase_gui import MainWindow


def test_lab_console_shell_when_window_opens() -> None:
    app = QApplication.instance() or QApplication([])
    win = MainWindow()

    win.show()
    app.processEvents()

    assert win.windowTitle() == "TOPAS Lab Console"
    assert isinstance(win.tabs, QStackedWidget)
    assert win.tabs.count() == 3
    assert win.tabs.currentWidget() is win.prepare_page
    assert [button.accessibleName() for button in win.workflow_buttons] == [
        "Prepare INP",
        "Analyze refinement",
        "Batch & Reports",
    ]
    assert "Launch TOPAS" not in {
        button.text() for button in win.findChildren(QPushButton)
    }
    assert not hasattr(win, "topas_edit")
    assert not hasattr(win, "btn_run")

    assert not win.btn_patch.isEnabled()
    assert not win.btn_load.isEnabled()
    assert not win.btn_plot.isEnabled()
    assert not win.btn_export_fig.isEnabled()
    assert "profile" in win.btn_load.toolTip().lower()

    assert not win.activity_body.isVisible()
    win.activity_toggle.click()
    app.processEvents()

    assert win.activity_body.isVisible()
    win.close()


def test_lab_console_actions_when_paths_change() -> None:
    app = QApplication.instance() or QApplication([])
    with TemporaryDirectory() as tmp:
        inp = Path(tmp) / "sample.inp"
        inp.write_text("' minimal test input\n", encoding="utf-8")
        win = MainWindow()

        win.inp_edit.setText(str(inp))
        win.show_workflow("analyze")
        app.processEvents()

        assert win.btn_analyze.isEnabled()
        assert win.tabs.currentWidget() is win.clean_tab
        assert win.workflow_buttons[1].isChecked()
        assert not win.btn_load.isEnabled()
        assert "Load a complete refinement" in win.canvas.empty_message
        win.close()
