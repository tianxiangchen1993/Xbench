#!/usr/bin/env python
"""
topas_multiphase_gui.py

PySide6 GUI for TOPAS multi-phase Rietveld output preparation and plotting.

Workflow:
1. Select a TOPAS .inp file.
2. Analyze phases.
3. Generate a patched INP with one HKL output per str phase.
4. Run the patched INP in TOPAS externally.
5. Select / auto-discover X_Yobs, Yobs_Ycalc_and_Difference, and phase HKL files.
6. Clean/export CSV tables.
7. Export a portable OriginPro import bundle, or launch OriginPro directly
   (via the optional 'originpro' package) to import and plot the data.
8. Preview and export a multi-phase Rietveld figure.

Required:
    pip install PySide6 numpy pandas matplotlib
"""

from __future__ import annotations

# ponytail: keep the legacy Qt controller intact for this visual-only migration;
# split by workflow controller once every scientific export path has direct tests.  # noqa: SIZE_OK

import os
import sys
import traceback
from pathlib import Path

# Pin the Qt binding BEFORE matplotlib chooses one.
#
# ``backend_qtagg`` binds to the first wrapper it finds, and its search
# order puts PyQt6 ahead of PySide6.  This module imports the backend
# above its own ``from PySide6 ...`` lines, so on a machine where PyQt6
# is also installed the canvas comes back as a PyQt6 widget while the
# window is a PySide6 one, and building the UI dies on:
#
#     self.setParent(parent)
#     TypeError: setParent(self, parent: QWidget|None): argument 1 has
#     unexpected type 'MainWindow'
#
# setdefault, so an environment that deliberately asks for something
# else still wins.
os.environ.setdefault("QT_API", "pyside6")

import numpy as np
import pandas as pd
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import topas_multiphase_core as core
from topas_folder_tab import FolderScanTab


class MplCanvas(FigureCanvas):
    def __init__(self, parent=None):
        self.figure = Figure(figsize=(9, 6))
        self.empty_message = ""
        super().__init__(self.figure)
        self.setParent(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(480, 320)

    def show_empty_state(self, message: str) -> None:
        self.empty_message = message
        self.figure.clf()
        axis = self.figure.add_subplot(111)
        axis.set_facecolor("#FCFDFE")
        axis.set_xticks([])
        axis.set_yticks([])
        for spine in axis.spines.values():
            spine.set_visible(False)
        axis.text(
            0.5,
            0.53,
            "No refinement loaded",
            ha="center",
            va="center",
            transform=axis.transAxes,
            color="#172033",
            fontsize=13,
            fontweight="semibold",
        )
        axis.text(
            0.5,
            0.45,
            message,
            ha="center",
            va="center",
            transform=axis.transAxes,
            color="#536174",
            fontsize=9,
            wrap=True,
        )
        self.figure.tight_layout(pad=1.5)
        self.draw_idle()

    def set_external_figure(self, fig):
        self.empty_message = ""
        self.figure.clf()
        src_ax = fig.axes[0]

        dst_ax = self.figure.add_subplot(111)

        # Re-create lines
        for line in src_ax.lines:
            dst_ax.plot(
                line.get_xdata(),
                line.get_ydata(),
                linestyle=line.get_linestyle(),
                marker=line.get_marker(),
                markersize=line.get_markersize(),
                markerfacecolor=line.get_markerfacecolor(),
                markeredgewidth=line.get_markeredgewidth(),
                linewidth=line.get_linewidth(),
                alpha=line.get_alpha(),
                label=line.get_label(),
            )

        # Re-create each phase's HKL ticks as one collection.  Drawing every
        # segment separately consumes Matplotlib's color cycle and produces a
        # misleading rainbow of phase markers.
        for coll in src_ax.collections:
            try:
                segs = coll.get_segments()
                if segs:
                    copied = LineCollection(
                        segs,
                        colors=coll.get_colors(),
                        linewidths=coll.get_linewidths(),
                        linestyles=coll.get_linestyles(),
                        alpha=coll.get_alpha(),
                        zorder=coll.get_zorder(),
                    )
                    copied.set_transform(dst_ax.transData)
                    dst_ax.add_collection(copied)
            except AttributeError:
                continue

        dst_ax.set_xlim(src_ax.get_xlim())
        dst_ax.set_ylim(src_ax.get_ylim())
        dst_ax.set_xlabel(src_ax.get_xlabel())
        dst_ax.set_ylabel(src_ax.get_ylabel())
        dst_ax.tick_params(direction="in", top=True, right=True)
        dst_ax.minorticks_on()

        # Copy text labels
        has_phase_margin = False
        for t in src_ax.texts:
            transform = dst_ax.transAxes if t.get_transform() == src_ax.transAxes else dst_ax.transData
            has_phase_margin |= transform is dst_ax.transAxes and t.get_position()[0] > 1.0
            dst_ax.text(
                t.get_position()[0],
                t.get_position()[1],
                t.get_text(),
                transform=transform,
                ha=t.get_ha(),
                va=t.get_va(),
                fontsize=t.get_fontsize(),
                color=t.get_color(),
                clip_on=t.get_clip_on(),
            )

        _, labels = dst_ax.get_legend_handles_labels()
        labels_clean = [x for x in labels if x and not x.startswith("_")]
        if labels_clean:
            dst_ax.legend(frameon=False, ncol=3, loc="upper center")

        rect = (0.0, 0.0, 0.86, 1.0) if has_phase_margin else None
        self.figure.tight_layout(pad=1.0, rect=rect)
        self.draw_idle()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("TOPAS Lab Console")
        self.resize(1500, 900)
        self.setMinimumSize(1100, 720)

        self.inp_path: Path | None = None
        self.patched_inp_path: Path | None = None
        self.phases: list[core.PhaseInfo] = []
        self.axis_kind = "x"

        self.profile: pd.DataFrame | None = None
        self.reflections: pd.DataFrame | None = None
        self.loaded_profile_sources: tuple[Path, Path] | None = None
        self.hkl_files: dict[str, Path] = {}
        self._build_ui()
        self._build_menu()
        self._apply_theme()
        self._build_shortcuts()
        self._sync_action_state()

    # ------------------------------------------------------------------
    # Theme
    # ------------------------------------------------------------------
    def _apply_theme(self) -> None:
        """Apply the unified xbench design-system stylesheet."""
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "xbench" / "src"))
            from xbench_app.theme import stylesheet
            base = stylesheet()
        except ImportError:
            base = ""

        # TOPAS-specific object-name and property overrides that the
        # shared xbench theme does not cover.
        topas_extra = """
        QFrame#commandBar {
            background: #FFFFFF;
            border-bottom: 1px solid #D6DDE7;
        }
        QFrame#workflowRail {
            background: #EEF2F6;
            border-right: 1px solid #D6DDE7;
        }
        QFrame#workspaceHeader, QFrame#activityHeader {
            background: #FFFFFF;
            border-bottom: 1px solid #D6DDE7;
        }
        QFrame#activityPanel {
            background: #FFFFFF;
            border-top: 1px solid #D6DDE7;
        }
        QLabel#appTitle {
            font-size: 12pt;
            font-weight: 600;
        }
        QLabel#workspaceTitle {
            font-size: 15pt;
            font-weight: 600;
        }
        QLabel#workspaceSubtitle, QLabel#contextPath, QLabel#helperText {
            color: #536174;
        }
        QLabel#railLabel {
            color: #536174;
            font-size: 9pt;
            font-weight: 600;
        }
        QPushButton[role="primary"] {
            color: #FFFFFF;
            background: #2457C5;
            border-color: #2457C5;
            font-weight: 600;
        }
        QPushButton[role="primary"]:hover {
            background: #1C46A0;
            border-color: #1C46A0;
        }
        QPushButton[role="primary"]:pressed {
            background: #173A86;
            border-color: #173A86;
        }
        QPushButton[role="primary"]:disabled {
            color: #FFFFFF;
            background: #9AA8BA;
            border-color: #9AA8BA;
        }
        QPushButton[role="nav"] {
            min-height: 42px;
            padding: 0 12px;
            text-align: left;
            color: #536174;
            background: transparent;
            border: 0;
            border-left: 3px solid transparent;
            border-radius: 0;
        }
        QPushButton[role="nav"]:hover {
            color: #172033;
            background: #FFFFFF;
        }
        QPushButton[role="nav"]:checked {
            color: #172033;
            background: #E4ECFF;
            border-left-color: #2457C5;
            font-weight: 600;
        }
        QTextEdit {
            background: #FFFFFF;
            border: 1px solid #D6DDE7;
            border-radius: 3px;
            padding: 6px;
            selection-background-color: #E4ECFF;
            selection-color: #172033;
        }
        QTextEdit:focus {
            border: 2px solid #2F6FED;
        }
        """
        self.setStyleSheet(base + topas_extra)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_menu(self):
        file_menu = self.menuBar().addMenu("&File")

        act_open = QAction("Open INP", self)
        act_open.triggered.connect(self.choose_inp)
        file_menu.addAction(act_open)

        act_scan = QAction("Scan folder", self)
        act_scan.triggered.connect(self._open_folder_scan)
        file_menu.addAction(act_scan)

        act_exit = QAction("Exit", self)
        act_exit.triggered.connect(self.close)
        file_menu.addAction(act_exit)

        view_menu = self.menuBar().addMenu("&View")
        act_activity = QAction("Toggle activity", self)
        act_activity.triggered.connect(self._toggle_activity)
        view_menu.addAction(act_activity)

    def _build_shortcuts(self) -> None:
        self.shortcuts = (
            QShortcut(QKeySequence("Ctrl+O"), self, activated=self.choose_inp),
            QShortcut(
                QKeySequence("Ctrl+Shift+O"),
                self,
                activated=self._open_folder_scan,
            ),
            QShortcut(
                QKeySequence("Ctrl+Return"),
                self,
                activated=self._run_context_action,
            ),
            QShortcut(QKeySequence("Ctrl+L"), self, activated=self._toggle_activity),
        )

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        command_bar = QFrame()
        command_bar.setObjectName("commandBar")
        command_bar.setFixedHeight(52)
        command_layout = QHBoxLayout(command_bar)
        command_layout.setContentsMargins(16, 8, 16, 8)
        command_layout.setSpacing(8)
        app_title = QLabel("TOPAS Lab Console")
        app_title.setObjectName("appTitle")
        command_layout.addWidget(app_title)
        command_layout.addSpacing(16)
        open_button = QPushButton("Open INP")
        open_button.clicked.connect(self.choose_inp)
        command_layout.addWidget(open_button)
        scan_button = QPushButton("Scan folder")
        scan_button.clicked.connect(self._open_folder_scan)
        command_layout.addWidget(scan_button)
        command_layout.addStretch(1)
        self.context_path = QLineEdit("No project loaded")
        self.context_path.setObjectName("contextPath")
        self.context_path.setReadOnly(True)
        self.context_path.setMinimumWidth(260)
        self.context_path.setMaximumWidth(760)
        command_layout.addWidget(self.context_path)
        root.addWidget(command_bar)

        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)
        root.addWidget(body, 1)

        self.workflow_rail = QFrame()
        self.workflow_rail.setObjectName("workflowRail")
        self.workflow_rail.setFixedWidth(208)
        rail_layout = QVBoxLayout(self.workflow_rail)
        rail_layout.setContentsMargins(12, 18, 12, 12)
        rail_layout.setSpacing(4)
        rail_label = QLabel("WORKFLOW")
        rail_label.setObjectName("railLabel")
        rail_layout.addWidget(rail_label)
        rail_layout.addSpacing(6)
        self.workflow_group = QButtonGroup(self)
        self.workflow_group.setExclusive(True)
        self.workflow_buttons: list[QPushButton] = []
        for key, label in (
            ("prepare", "Prepare INP"),
            ("analyze", "Analyze refinement"),
            ("batch", "Batch & Reports"),
        ):
            button = QPushButton(label)
            button.setText(label.replace("&", "&&"))
            button.setAccessibleName(label)
            button.setCheckable(True)
            button.setProperty("role", "nav")
            button.clicked.connect(
                lambda checked=False, workflow=key: self.show_workflow(workflow)
            )
            self.workflow_group.addButton(button)
            self.workflow_buttons.append(button)
            rail_layout.addWidget(button)
        rail_layout.addStretch(1)
        external_note = QLabel(
            "TOPAS execution stays external.\nThis app prepares, inspects, and exports data."
        )
        external_note.setObjectName("helperText")
        external_note.setWordWrap(True)
        rail_layout.addWidget(external_note)
        body_layout.addWidget(self.workflow_rail)

        workspace = QWidget()
        workspace_layout = QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(0)
        body_layout.addWidget(workspace, 1)

        header = QFrame()
        header.setObjectName("workspaceHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(20, 12, 20, 12)
        title_layout = QVBoxLayout()
        title_layout.setSpacing(2)
        self.workspace_title = QLabel()
        self.workspace_title.setObjectName("workspaceTitle")
        self.workspace_subtitle = QLabel()
        self.workspace_subtitle.setObjectName("workspaceSubtitle")
        title_layout.addWidget(self.workspace_title)
        title_layout.addWidget(self.workspace_subtitle)
        header_layout.addLayout(title_layout, 1)
        self.context_action = QPushButton()
        self.context_action.setProperty("role", "primary")
        self.context_action.clicked.connect(self._run_context_action)
        header_layout.addWidget(self.context_action)
        workspace_layout.addWidget(header)

        self.tabs = QStackedWidget()
        self._build_input_tab()
        self._build_phase_tab()
        self._build_clean_tab()
        self._build_folder_tab()

        self.prepare_page = QWidget()
        prepare_layout = QVBoxLayout(self.prepare_page)
        prepare_layout.setContentsMargins(16, 16, 16, 16)
        prepare_splitter = QSplitter(Qt.Orientation.Vertical)
        prepare_splitter.setChildrenCollapsible(False)
        prepare_splitter.addWidget(self.input_panel)
        prepare_splitter.addWidget(self.phase_panel)
        prepare_splitter.setStretchFactor(0, 0)
        prepare_splitter.setStretchFactor(1, 1)
        prepare_splitter.setSizes([330, 420])
        prepare_layout.addWidget(prepare_splitter)

        self.clean_tab = QWidget()
        analyze_layout = QVBoxLayout(self.clean_tab)
        analyze_layout.setContentsMargins(0, 0, 0, 0)
        analyze_splitter = QSplitter(Qt.Orientation.Horizontal)
        analyze_splitter.setChildrenCollapsible(False)
        analyze_splitter.addWidget(self.clean_scroll)

        plot_panel = QWidget()
        plot_layout = QVBoxLayout(plot_panel)
        plot_layout.setContentsMargins(16, 12, 16, 16)
        plot_toolbar = QHBoxLayout()
        plot_mode = QLabel("Plot")
        plot_mode.setObjectName("railLabel")
        plot_toolbar.addWidget(plot_mode)
        plot_toolbar.addStretch(1)
        self.btn_plot = QPushButton("Refresh plot")
        self.btn_plot.clicked.connect(self.preview_plot)
        plot_toolbar.addWidget(self.btn_plot)
        self.btn_export_fig = QPushButton("Export figure")
        self.btn_export_fig.clicked.connect(self.export_figure)
        plot_toolbar.addWidget(self.btn_export_fig)
        plot_layout.addLayout(plot_toolbar)
        self.canvas = MplCanvas(self)
        self.canvas.show_empty_state(
            "Load a complete refinement to preview Yobs, Ycalc, Ydiff, and phase ticks."
        )
        plot_layout.addWidget(self.canvas, 1)
        analyze_splitter.addWidget(plot_panel)
        analyze_splitter.setStretchFactor(0, 0)
        analyze_splitter.setStretchFactor(1, 1)
        analyze_splitter.setSizes([360, 920])
        analyze_layout.addWidget(analyze_splitter)
        self.analyze_splitter = analyze_splitter

        self.tabs.addWidget(self.prepare_page)
        self.tabs.addWidget(self.clean_tab)
        self.tabs.addWidget(self.folder_tab)
        workspace_layout.addWidget(self.tabs, 1)

        activity_panel = QFrame()
        activity_panel.setObjectName("activityPanel")
        activity_layout = QVBoxLayout(activity_panel)
        activity_layout.setContentsMargins(0, 0, 0, 0)
        activity_layout.setSpacing(0)
        activity_header = QFrame()
        activity_header.setObjectName("activityHeader")
        activity_header_layout = QHBoxLayout(activity_header)
        activity_header_layout.setContentsMargins(16, 4, 16, 4)
        self.activity_toggle = QPushButton("Show activity")
        self.activity_toggle.setCheckable(True)
        self.activity_toggle.clicked.connect(self._toggle_activity)
        activity_header_layout.addWidget(self.activity_toggle)
        activity_header_layout.addStretch(1)
        self.activity_state = QLabel("Idle")
        self.activity_state.setObjectName("helperText")
        activity_header_layout.addWidget(self.activity_state)
        activity_layout.addWidget(activity_header)
        self.activity_body = QWidget()
        activity_body_layout = QVBoxLayout(self.activity_body)
        activity_body_layout.setContentsMargins(16, 8, 16, 12)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(140)
        self.log.setMaximumHeight(220)
        activity_body_layout.addWidget(self.log)
        activity_layout.addWidget(self.activity_body)
        self.activity_body.setVisible(False)
        root.addWidget(activity_panel)
        self.show_workflow("prepare")
        self.statusBar().showMessage("Ready · no project loaded")

    def _build_input_tab(self):
        self.input_panel = QWidget()
        layout = QVBoxLayout(self.input_panel)
        layout.setContentsMargins(0, 0, 0, 0)

        group = QGroupBox("Source")
        form = QGridLayout(group)

        self.inp_edit = QLineEdit()
        self.inp_edit.setPlaceholderText("Select a TOPAS .inp source file")
        self.inp_edit.textChanged.connect(self._sync_action_state)
        btn = QPushButton("Browse")
        btn.clicked.connect(self.choose_inp)
        form.addWidget(QLabel("INP file"), 0, 0)
        form.addWidget(self.inp_edit, 0, 1)
        form.addWidget(btn, 0, 2)

        self.output_dir_edit = QLineEdit()
        btn_out = QPushButton("Output folder")
        btn_out.clicked.connect(self.choose_output_dir)
        form.addWidget(QLabel("Output folder"), 1, 0)
        form.addWidget(self.output_dir_edit, 1, 1)
        form.addWidget(btn_out, 1, 2)

        layout.addWidget(group)

        buttons = QHBoxLayout()
        self.btn_analyze = QPushButton("Analyze INP")
        self.btn_analyze.clicked.connect(self.analyze_inp)
        buttons.addWidget(self.btn_analyze)

        self.btn_patch = QPushButton("Generate Multi-Phase INP")
        self.btn_patch.clicked.connect(self.generate_patched_inp)
        buttons.addWidget(self.btn_patch)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        external_group = QGroupBox("External TOPAS step")
        external_layout = QVBoxLayout(external_group)
        external_text = QLabel(
            "After generation, run the new INP in TOPAS outside this application, "
            "then continue in Analyze refinement."
        )
        external_text.setObjectName("helperText")
        external_text.setWordWrap(True)
        external_layout.addWidget(external_text)
        self.generated_inp_label = QLabel("No generated INP yet")
        self.generated_inp_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        external_layout.addWidget(self.generated_inp_label)
        layout.addWidget(external_group)

        self.inp_summary = QTextEdit()
        self.inp_summary.setReadOnly(True)
        self.inp_summary.setPlaceholderText(
            "Phase count, axis type, and existing output declarations appear here."
        )
        layout.addWidget(self.inp_summary, 1)

    def _build_phase_tab(self):
        self.phase_panel = QWidget()
        layout = QVBoxLayout(self.phase_panel)
        layout.setContentsMargins(0, 0, 0, 0)

        self.phase_table = QTableWidget(0, 6)
        self.phase_table.setHorizontalHeaderLabels(
            ["#", "Phase", "Space group", "Expected HKL file", "Status", "Reflections"]
        )
        self.phase_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.phase_table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.Stretch
        )
        layout.addWidget(self.phase_table, 1)

        row = QHBoxLayout()
        btn_discover = QPushButton("Auto-discover HKL files")
        btn_discover.clicked.connect(self.auto_discover_hkl)
        row.addWidget(btn_discover)

        btn_assign = QPushButton("Assign selected phase HKL")
        btn_assign.clicked.connect(self.assign_phase_hkl)
        row.addWidget(btn_assign)

        row.addStretch(1)
        layout.addLayout(row)

        note = QLabel(
            "Each TOPAS str phase should have its own HKL reflection list. "
            "The current Li100 legacy HKL file is only the final LiMn2O4 phase."
        )
        note.setWordWrap(True)
        note.setObjectName("helperText")
        layout.addWidget(note)

    def _build_clean_tab(self):
        clean_controls = QWidget()
        clean_controls.setMinimumWidth(320)
        clean_controls.setMaximumWidth(430)
        layout = QVBoxLayout(clean_controls)
        layout.setContentsMargins(16, 12, 12, 16)

        group = QGroupBox("Profile files")
        grid = QGridLayout(group)

        self.xy_edit = QLineEdit()
        self.xy_edit.textChanged.connect(
            lambda text: self.xy_edit.setToolTip(text.strip() or "X/Yobs profile file")
        )
        self.xy_edit.textChanged.connect(self._sync_action_state)
        btn_xy = QPushButton("Browse")
        btn_xy.clicked.connect(self.choose_xy)
        grid.addWidget(QLabel("X + Yobs"), 0, 0)
        grid.addWidget(self.xy_edit, 0, 1)
        grid.addWidget(btn_xy, 0, 2)

        self.fit_edit = QLineEdit()
        self.fit_edit.textChanged.connect(
            lambda text: self.fit_edit.setToolTip(text.strip() or "Yobs/Ycalc/Ydiff profile file")
        )
        self.fit_edit.textChanged.connect(self._sync_action_state)
        btn_fit = QPushButton("Browse")
        btn_fit.clicked.connect(self.choose_fit)
        grid.addWidget(QLabel("Yobs + Ycalc + Ydiff"), 1, 0)
        grid.addWidget(self.fit_edit, 1, 1)
        grid.addWidget(btn_fit, 1, 2)

        layout.addWidget(group)

        options = QGroupBox("Plot options")
        form = QFormLayout(options)

        self.diff_spin = QDoubleSpinBox()
        self.diff_spin.setRange(0.02, 1.0)
        self.diff_spin.setSingleStep(0.02)
        self.diff_spin.setValue(0.18)
        form.addRow("Difference offset fraction", self.diff_spin)

        self.phase_gap_spin = QDoubleSpinBox()
        self.phase_gap_spin.setRange(0.02, 0.25)
        self.phase_gap_spin.setSingleStep(0.01)
        self.phase_gap_spin.setValue(0.055)
        form.addRow("HKL row spacing fraction", self.phase_gap_spin)

        self.sample_edit = QLineEdit("Li100")
        form.addRow("Sample label", self.sample_edit)

        layout.addWidget(options)

        row = QGridLayout()
        row.setHorizontalSpacing(6)
        row.setVerticalSpacing(6)
        self.btn_auto_profile = QPushButton("Auto-discover profiles")
        self.btn_auto_profile.clicked.connect(self.auto_discover_profile)

        self.btn_load = QPushButton("Load && Clean")
        self.btn_load.setAccessibleName("Load & Clean")
        self.btn_load.setProperty("role", "primary")
        self.btn_load.clicked.connect(self.load_and_clean)

        self.btn_export = QPushButton("Export CSV")
        self.btn_export.clicked.connect(self.export_csv)

        self.btn_export_merged = QPushButton("Export merged CSV")
        self.btn_export_merged.setToolTip(
            "Export cleaned_all.csv with one 2theta/h/k/l group per phase"
        )
        self.btn_export_merged.clicked.connect(self.export_merged_csv)
        self.btn_export_originpro = QPushButton("Export OriginPro")
        self.btn_export_originpro.setToolTip(
            "Launch OriginPro, import the merged data, and plot it "
            "(requires 'pip install originpro' + OriginPro on Windows); "
            "also exports a portable UTF-8 CSV/Excel/import-guide fallback"
        )
        self.btn_export_originpro.clicked.connect(self.export_originpro)
        for index, button in enumerate(
            (
                self.btn_auto_profile,
                self.btn_load,
                self.btn_export,
                self.btn_export_merged,
                self.btn_export_originpro,
            )
        ):
            button.setMinimumWidth(button.sizeHint().width())
            row.addWidget(button, index // 2, index % 2)
        row.setColumnStretch(0, 1)
        row.setColumnStretch(1, 1)

        layout.addLayout(row)

        self.data_summary = QTextEdit()
        self.data_summary.setReadOnly(True)
        self.data_summary.setPlaceholderText(
            "Loaded point count, axis range, consistency checks, and phase coverage appear here."
        )
        layout.addWidget(self.data_summary, 1)
        self.clean_scroll = QScrollArea()
        self.clean_scroll.setWidgetResizable(True)
        self.clean_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.clean_scroll.setWidget(clean_controls)

    def _build_folder_tab(self):
        self.folder_tab = FolderScanTab(self)

    def show_workflow(self, workflow: str) -> None:
        workflows = {
            "prepare": (
                0,
                "Prepare INP",
                "Inspect phases and generate an INP with one HKL output per phase.",
                "Analyze INP",
            ),
            "analyze": (
                1,
                "Analyze refinement",
                "Load profile outputs, verify consistency, preview, and export.",
                "Load && Clean",
            ),
            "batch": (
                2,
                "Batch & Reports",
                "Scan a result tree, inspect candidates, and export selected results.",
                "Scan folder",
            ),
        }
        index, title, subtitle, action = workflows[workflow]
        self.tabs.setCurrentIndex(index)
        self.workflow_buttons[index].setChecked(True)
        self.workspace_title.setText(title)
        self.workspace_subtitle.setText(subtitle)
        self.context_action.setText(action)
        self.context_action.setAccessibleName(action.replace("&&", "&"))
        self._sync_action_state()

    def _open_folder_scan(self) -> None:
        self.show_workflow("batch")
        self.folder_tab.choose_root()

    def _run_context_action(self) -> None:
        if not self.context_action.isEnabled():
            return
        index = self.tabs.currentIndex()
        if index == 0:
            if self.inp_path and self.phases:
                self.generate_patched_inp()
            else:
                self.analyze_inp()
        elif index == 1:
            self.load_and_clean()
        else:
            self.folder_tab.scan()

    def _toggle_activity(self) -> None:
        visible = not self.activity_body.isVisible()
        self.activity_body.setVisible(visible)
        self.activity_toggle.setChecked(visible)
        self.activity_toggle.setText("Hide activity" if visible else "Show activity")

    def _sync_action_state(self) -> None:
        inp_text = self.inp_edit.text().strip()
        inp = Path(inp_text).expanduser() if inp_text else None
        inp_ready = bool(inp and inp.is_file() and inp.suffix.lower() == ".inp")
        phases_ready = bool(
            inp_ready
            and self.inp_path
            and inp.resolve() == self.inp_path.resolve()
            and self.phases
        )

        xy_text = self.xy_edit.text().strip()
        fit_text = self.fit_edit.text().strip()
        xy = Path(xy_text).expanduser() if xy_text else None
        fit = Path(fit_text).expanduser() if fit_text else None
        profiles_ready = bool(
            xy
            and fit
            and xy.is_file()
            and fit.is_file()
            and self.phases
            and any(path.is_file() for path in self.hkl_files.values())
        )
        current_profile_sources = (
            (xy.resolve(), fit.resolve()) if xy and fit and xy.is_file() and fit.is_file() else None
        )
        data_ready = bool(
            self.profile is not None
            and self.reflections is not None
            and current_profile_sources == self.loaded_profile_sources
        )

        self.btn_analyze.setEnabled(inp_ready)
        self.btn_analyze.setToolTip(
            "" if inp_ready else "Select an existing .inp file first."
        )
        self.btn_patch.setEnabled(phases_ready)
        self.btn_patch.setToolTip(
            "" if phases_ready else "Analyze a valid INP with at least one phase first."
        )
        self.btn_auto_profile.setEnabled(inp_ready)
        self.btn_load.setEnabled(profiles_ready)
        self.btn_load.setToolTip(
            ""
            if profiles_ready
            else "Select two valid profile files and load at least one phase HKL file."
        )
        for button in (
            self.btn_export,
            self.btn_export_merged,
            self.btn_export_originpro,
            self.btn_plot,
            self.btn_export_fig,
        ):
            button.setEnabled(data_ready)
            if not data_ready:
                button.setToolTip("Load and clean a refinement dataset first.")

        if inp_ready:
            self.context_path.setText(str(inp))
            self.context_path.setToolTip(str(inp))
        else:
            self.context_path.setText("No project loaded")
            self.context_path.setToolTip("")

        if data_ready:
            sample = self.sample_edit.text().strip() or "Unnamed sample"
            self.statusBar().showMessage(
                f"{sample} · {self.axis_kind} · "
                f"{len(self.hkl_files)}/{len(self.phases)} phase files · dataset loaded"
            )
        elif inp_ready:
            self.statusBar().showMessage(
                f"{inp.name} · {self.axis_kind} · {len(self.phases)} phases"
            )
        else:
            self.statusBar().showMessage("Ready · no project loaded")

        current_index = self.tabs.currentIndex()
        if current_index == 0:
            self.context_action.setText(
                "Generate multi-phase INP" if phases_ready else "Analyze INP"
            )
            self.context_action.setEnabled(phases_ready or inp_ready)
        elif current_index == 1:
            self.context_action.setText("Load && Clean")
            self.context_action.setAccessibleName("Load & Clean")
            self.context_action.setEnabled(profiles_ready)
        else:
            self.context_action.setText("Scan folder")
            root_text = self.folder_tab.root_edit.text().strip()
            self.context_action.setEnabled(bool(root_text and Path(root_text).is_dir()))

    def resizeEvent(self, event) -> None:
        self.workflow_rail.setVisible(self.width() >= 1360)
        super().resizeEvent(event)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def write_log(self, text: str):
        self.log.append(text)
        self.activity_state.setText(text.replace("[", "").replace("]", " ").strip())

    def show_error(self, title: str, exc: Exception | str):
        msg = str(exc)
        try:
            with (Path.cwd() / "topas_gui_errors.log").open("a", encoding="utf-8") as handle:
                handle.write(f"[{title}] {msg}\n")
                if isinstance(exc, BaseException):
                    traceback.print_exception(exc, file=handle)
                handle.write("\n")
        except OSError:
            pass
        self.write_log(f"[ERROR] {title}: {msg}")
        # Avoid nested modal dialogs from Qt signal callbacks on macOS.
        self.statusBar().showMessage(f"{title}: {msg}", 15000)

    def current_folder(self) -> Path:
        txt = self.output_dir_edit.text().strip()
        if txt:
            return Path(txt)
        if self.inp_path:
            return self.inp_path.parent
        return Path.cwd()

    # ------------------------------------------------------------------
    # File selection
    # ------------------------------------------------------------------
    def choose_inp(self):
        try:
            path, _ = QFileDialog.getOpenFileName(
                self, "Select TOPAS INP", str(self.current_folder()), "TOPAS INP (*.inp);;All files (*)"
            )
            if path:
                self.inp_edit.setText(path)
                self.inp_path = Path(path)
                self.output_dir_edit.setText(str(self.inp_path.parent))
                self.show_workflow("prepare")
                self.analyze_inp()
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.show_error("Choose INP failed", exc)

    def choose_output_dir(self):
        try:
            path = QFileDialog.getExistingDirectory(
                self, "Select output folder", str(self.current_folder())
            )
            if path:
                self.output_dir_edit.setText(path)
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.show_error("Choose output folder failed", exc)

    def choose_xy(self):
        try:
            path, _ = QFileDialog.getOpenFileName(
                self, "Select X/Yobs file", str(self.current_folder()), "Data (*.xy *.xye *.txt);;All files (*)"
            )
            if path:
                self.xy_edit.setText(path)
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.show_error("Choose profile failed", exc)

    def choose_fit(self):
        try:
            path, _ = QFileDialog.getOpenFileName(
                self, "Select Yobs/Ycalc/Difference file", str(self.current_folder()), "Text (*.txt *.xy);;All files (*)"
            )
            if path:
                self.fit_edit.setText(path)
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.show_error("Choose fit file failed", exc)

    # ------------------------------------------------------------------
    # INP analysis / patching
    # ------------------------------------------------------------------
    def analyze_inp(self):
        try:
            path = Path(self.inp_edit.text().strip())
            if not path.exists():
                raise FileNotFoundError("Please select a valid .inp file.")

            self.inp_path = path
            self.phases = core.parse_inp_phases(path)
            self.axis_kind = core.detect_axis_kind(path)
            outputs = core.parse_declared_output_files(path)

            lines = [
                f"INP: {path}",
                f"Detected x-axis: {self.axis_kind}",
                f"Number of str phases: {len(self.phases)}",
                "",
            ]

            for p in self.phases:
                p.hkl_filename = core.build_phase_hkl_filename(path, p)
                lines.append(
                    f"P{p.index:02d}: {p.name} | SG={p.space_group} | "
                    f"line {p.str_line}"
                )

            lines.extend(["", "Existing output declarations:"])
            for k, v in outputs.items():
                lines.append(f"  {k}: {v}")

            self.inp_summary.setPlainText("\n".join(lines))
            self.populate_phase_table()

            self.write_log(
                f"[OK] Parsed {len(self.phases)} phases from {path.name}; "
                f"x-axis = {self.axis_kind}."
            )

            self.auto_discover_profile()
            self.auto_discover_hkl()
            self._sync_action_state()

        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.show_error("Analyze INP failed", exc)
            self._sync_action_state()

    def generate_patched_inp(self):
        try:
            if not self.inp_path:
                self.analyze_inp()
            if not self.inp_path:
                return

            outdir = self.current_folder()
            out = outdir / (self.inp_path.stem + "_multiphase_hkl.inp")
            patched, phases = core.patch_inp_for_multiphase_hkl(
                self.inp_path, out
            )
            self.patched_inp_path = patched
            self.phases = phases
            self.populate_phase_table()
            self.generated_inp_label.setText(str(patched))
            self.generated_inp_label.setToolTip(str(patched))

            self.write_log(f"[OK] Patched INP written: {patched}")
            for p in phases:
                self.write_log(
                    f"     P{p.index:02d} {p.name} -> {p.hkl_filename}"
                )

            QMessageBox.information(
                self,
                "Multi-phase INP created",
                "The patched INP now contains one HKL output per str phase.\n\n"
                f"{patched}\n\nRun this file in TOPAS externally, then return to Analyze refinement.",
            )
            self._sync_action_state()
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.show_error("Generate patched INP failed", exc)

    # ------------------------------------------------------------------
    # Phase table
    # ------------------------------------------------------------------
    def populate_phase_table(self):
        self.phase_table.setRowCount(len(self.phases))
        for row, p in enumerate(self.phases):
            expected = core.build_phase_hkl_filename(self.inp_path, p) if self.inp_path else p.hkl_filename
            vals = [
                str(p.index),
                p.name,
                p.space_group,
                expected,
                "not found",
                "",
            ]
            for col, value in enumerate(vals):
                item = QTableWidgetItem(value)
                if col == 0:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.phase_table.setItem(row, col, item)
        self.refresh_phase_status()

    def refresh_phase_status(self):
        for row, p in enumerate(self.phases):
            path = self.hkl_files.get(p.name)
            status = "found" if path and Path(path).exists() else "not found"
            reflections = ""
            if path and Path(path).exists():
                try:
                    arr = np.loadtxt(path)
                    if arr.ndim == 1:
                        arr = arr.reshape(1, -1)
                    reflections = str(len(arr))
                except (OSError, ValueError):
                    reflections = "?"
            self.phase_table.setItem(row, 4, QTableWidgetItem(status))
            self.phase_table.setItem(row, 5, QTableWidgetItem(reflections))

    def auto_discover_hkl(self):
        try:
            if not self.inp_path or not self.phases:
                return
            folder = self.current_folder()
            found = core.discover_phase_hkl_files(folder, self.inp_path, self.phases)
            self.hkl_files.update(found)
            self.refresh_phase_status()
            self._sync_action_state()

            if found:
                for name, path in found.items():
                    self.write_log(f"[HKL] {name}: {path.name}")
            elif self.hkl_files:
                retained = {
                    name: path for name, path in self.hkl_files.items()
                    if Path(path).exists()
                }
                if retained:
                    self.refresh_phase_status()
                    self.write_log(
                        f"[HKL] Retained {len(retained)}/{len(self.phases)} candidate HKL files."
                    )
                    return
            self.write_log(
                "[HKL] No phase-specific files found yet. "
                "Generate/run the patched INP first."
            )
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.show_error("HKL discovery failed", exc)

    def assign_phase_hkl(self):
        row = self.phase_table.currentRow()
        if row < 0 or row >= len(self.phases):
            QMessageBox.information(self, "Assign HKL", "Select a phase row first.")
            return

        p = self.phases[row]
        path, _ = QFileDialog.getOpenFileName(
            self,
            f"Select HKL file for {p.name}",
            str(self.current_folder()),
            "HKL text (*.txt *.xy);;All files (*)",
        )
        if path:
            self.hkl_files[p.name] = Path(path)
            self.refresh_phase_status()
            self.write_log(f"[HKL] Assigned {p.name}: {path}")
            self._sync_action_state()

    # ------------------------------------------------------------------
    # Profile discovery / cleaning
    # ------------------------------------------------------------------
    def auto_discover_profile(self):
        try:
            if not self.inp_path:
                return
            folder = self.current_folder()
            declared = core.parse_declared_output_files(self.inp_path)

            if "x_yobs" in declared:
                p = folder / declared["x_yobs"]
                if p.exists():
                    self.xy_edit.setText(str(p))

            if "fit" in declared:
                p = folder / declared["fit"]
                if p.exists():
                    self.fit_edit.setText(str(p))

            if not self.xy_edit.text().strip():
                cands = sorted(folder.glob("*_X_Yobs.xy"))
                if len(cands) == 1:
                    self.xy_edit.setText(str(cands[0]))

            if not self.fit_edit.text().strip():
                cands = sorted(folder.glob("*_Yobs_Ycalc_and_Difference.txt"))
                if len(cands) == 1:
                    self.fit_edit.setText(str(cands[0]))
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.show_error("Profile discovery failed", exc)

    def load_and_clean(self):
        try:
            if not self.phases and self.inp_path:
                self.analyze_inp()

            xy_text = self.xy_edit.text().strip()
            fit_text = self.fit_edit.text().strip()

            if not xy_text or not fit_text:
                self.auto_discover_profile()
                xy_text = self.xy_edit.text().strip()
                fit_text = self.fit_edit.text().strip()

            if not xy_text:
                raise FileNotFoundError("Please select an X/Yobs file first.")
            if not fit_text:
                raise FileNotFoundError("Please select a Yobs/Ycalc/Difference file first.")

            xy = Path(xy_text).expanduser()
            fit = Path(fit_text).expanduser()
            if not xy.exists():
                raise FileNotFoundError(f"X/Yobs file not found: {xy}")
            if not fit.exists():
                raise FileNotFoundError(f"Yobs/Ycalc/Difference file not found: {fit}")
            if not xy.is_file():
                raise ValueError(f"Selected X/Yobs path is not a file: {xy}")
            if not fit.is_file():
                raise ValueError(f"Selected Yobs/Ycalc/Difference path is not a file: {fit}")

            self.profile = core.load_profile(xy, fit)
            self.loaded_profile_sources = (xy.resolve(), fit.resolve())

            self.auto_discover_hkl()
            self.reflections = core.build_reflection_table(
                self.phases,
                self.hkl_files,
                self.profile,
                self.axis_kind,
            )

            n_phase_loaded = (
                int(self.reflections["phase"].nunique())
                if self.reflections is not None and not self.reflections.empty
                else 0
            )

            lines = [
                f"Profile points: {len(self.profile)}",
                f"x range: {self.profile['x'].min():.6g} -> {self.profile['x'].max():.6g}",
                f"axis: {self.axis_kind}",
                f"max Yobs cross-file error: {self.profile.attrs.get('max_yobs_crossfile_error', float('nan')):.3e}",
                f"max |(Yobs-Ycalc)-Ydiff|: {self.profile.attrs.get('max_ydiff_identity_error', float('nan')):.3e}",
                f"HKL phases loaded: {n_phase_loaded}/{len(self.phases)}",
                f"HKL reflections in plotted x-range: {0 if self.reflections is None else len(self.reflections)}",
            ]

            if self.reflections is not None and not self.reflections.empty:
                lines.append("")
                for p in self.phases:
                    n = int((self.reflections["phase"] == p.name).sum())
                    lines.append(f"P{p.index:02d} {p.name}: {n} reflections")

            self.data_summary.setPlainText("\n".join(lines))
            self.write_log("[OK] Profile and available HKL files loaded.")
            self._sync_action_state()
            self.preview_plot()

        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.show_error("Load & Clean failed", exc)

    def export_csv(self):
        try:
            if self.profile is None or self.reflections is None:
                self.load_and_clean()
            if self.profile is None or self.reflections is None:
                return

            outdir = self.current_folder()
            base = self.sample_edit.text().strip() or (
                self.inp_path.stem if self.inp_path else "TOPAS"
            )

            paths = core.export_cleaned_data(
                outdir,
                base,
                self.profile,
                self.reflections,
            )
            # The GUI's primary combined CSV uses the phase-grouped wide layout;
            # preserve the legacy long layout under an explicit compatibility name.
            legacy_path = outdir / f"{base}_cleaned_long.csv"
            legacy_path.write_bytes(paths["combined"].read_bytes())
            core.build_phase_wide_table(
                self.profile, self.reflections
            ).to_csv(paths["combined"], index=False)
            paths["legacy_combined"] = legacy_path
            paths["excel"] = core.export_excel_workbook(
                outdir / f"{base}.xlsx", self.profile, self.reflections
            )
            for key, path in paths.items():
                self.write_log(f"[CSV] {key}: {path}")

            QMessageBox.information(
                self,
                "CSV exported",
                "\n".join(str(p) for p in paths.values()),
            )
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.show_error("CSV export failed", exc)

    def export_merged_csv(self):
        """Export only the phase-grouped wide CSV requested for merged data."""
        try:
            if self.profile is None or self.reflections is None:
                self.load_and_clean()
            if self.profile is None or self.reflections is None:
                return
            outdir = self.current_folder()
            base = self.sample_edit.text().strip() or (
                self.inp_path.stem if self.inp_path else "TOPAS"
            )
            target = outdir / f"{base}_cleaned_all.csv"
            core.build_phase_wide_table(
                self.profile, self.reflections
            ).to_csv(target, index=False)
            self.write_log(f"[CSV] merged: {target}")
            self.statusBar().showMessage(f"Merged CSV exported: {target}", 15000)
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.show_error("Merged CSV export failed", exc)

    def export_originpro(self):
        """Launch OriginPro to import the merged data, with a portable-file fallback."""
        try:
            if self.profile is None or self.reflections is None:
                self.load_and_clean()
            if self.profile is None or self.reflections is None:
                return
            outdir = self.current_folder()
            base = self.sample_edit.text().strip() or (
                self.inp_path.stem if self.inp_path else "TOPAS"
            )

            # Always write the portable CSV/Excel/guide bundle first: it has no
            # extra dependency and remains a usable fallback.
            paths = core.export_originpro_bundle(
                outdir,
                base,
                self.profile,
                self.reflections,
                self.axis_kind,
            )
            for path in paths.values():
                self.write_log(f"[ORIGIN] {path}")

            # Then attempt to actually drive OriginPro via the 'originpro'
            # package (requires OriginPro installed on Windows + the package).
            opju_path = None
            origin_error = None
            try:
                opju_path = core.export_to_originpro(
                    outdir,
                    base,
                    self.profile,
                    self.reflections,
                    self.axis_kind,
                    sample_name=base,
                )
            except Exception as exc:  # noqa: BLE001 - optional automation path
                origin_error = exc

            if opju_path is not None:
                self.write_log(f"[ORIGIN] OriginPro project saved: {opju_path}")
                self.statusBar().showMessage(
                    f"OriginPro opened and data imported: {opju_path}",
                    15000,
                )
                QMessageBox.information(
                    self,
                    "OriginPro export",
                    "OriginPro was launched and the merged data was imported "
                    "and plotted.\n\n"
                    f"Project saved: {opju_path}\n\n"
                    "Portable backup files:\n"
                    + "\n".join(str(path) for path in paths.values()),
                )
            else:
                self.write_log(f"[ORIGIN] OriginPro automation unavailable: {origin_error}")
                self.statusBar().showMessage(
                    f"OriginPro bundle exported (automation unavailable): {paths['originpro_csv']}",
                    15000,
                )
                QMessageBox.warning(
                    self,
                    "OriginPro export",
                    "Could not launch OriginPro automatically:\n"
                    f"{origin_error}\n\n"
                    "A portable import bundle was exported instead:\n"
                    + "\n".join(str(path) for path in paths.values()),
                )
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.show_error("OriginPro export failed", exc)

    # ------------------------------------------------------------------
    # Plot
    # ------------------------------------------------------------------
    def preview_plot(self):
        try:
            if self.profile is None or self.reflections is None:
                return

            fig = core.make_rietveld_figure(
                self.profile,
                self.reflections,
                axis_kind=self.axis_kind,
                sample_name=self.sample_edit.text().strip(),
                diff_offset_fraction=self.diff_spin.value(),
                phase_row_fraction=self.phase_gap_spin.value(),
            )
            self.canvas.set_external_figure(fig)

            # Close the temporary pyplot-managed figure after copying it.
            import matplotlib.pyplot as plt
            plt.close(fig)

        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.show_error("Plot failed", exc)

    def export_figure(self):
        try:
            if self.profile is None or self.reflections is None:
                self.load_and_clean()
            if self.profile is None or self.reflections is None:
                return

            fig = core.make_rietveld_figure(
                self.profile,
                self.reflections,
                axis_kind=self.axis_kind,
                sample_name=self.sample_edit.text().strip(),
                diff_offset_fraction=self.diff_spin.value(),
                phase_row_fraction=self.phase_gap_spin.value(),
            )

            outdir = self.current_folder()
            base = (self.sample_edit.text().strip() or "TOPAS") + "_Rietveld"
            paths = core.save_figure_bundle(fig, outdir, base)

            import matplotlib.pyplot as plt
            plt.close(fig)

            for key, path in paths.items():
                self.write_log(f"[FIG] {key}: {path}")

            QMessageBox.information(
                self,
                "Figure exported",
                "\n".join(str(p) for p in paths.values()),
            )
        except Exception as exc:  # noqa: BLE001 - GUI event boundary
            self.show_error("Figure export failed", exc)


def main():
    def log_uncaught(exc_type, exc_value, exc_traceback):
        # stderr first, and always.  XBench starts this tool with its
        # output redirected to _logs/launch_topas.log and shows that file
        # when the process dies early; writing only to a file in the
        # working directory left that log empty, so a crash looked like
        # a bare exit code with no reason attached.
        traceback.print_exception(exc_type, exc_value, exc_traceback, file=sys.stderr)
        try:
            with (Path.cwd() / "topas_gui_errors.log").open("a", encoding="utf-8") as handle:
                traceback.print_exception(exc_type, exc_value, exc_traceback, file=handle)
                handle.write("\n")
        except OSError:
            pass

    sys.excepthook = log_uncaught
    app = QApplication(sys.argv)
    app.setApplicationName("TOPAS Lab Console")
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
