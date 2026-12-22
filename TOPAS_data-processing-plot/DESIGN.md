# TOPAS Lab Console Design System

> Status: implemented baseline, validated in the PyQt6 desktop surface
> Direction: Fathom scientific narrative + Pentagram/Swiss information architecture
> Platform: PyQt6 desktop, Windows-first, cross-platform-safe

## 1. Principles

TOPAS Lab Console is a scientific workbench for preparing, inspecting, comparing, and exporting refinement results. It must feel precise and calm under high information density. The interface is an operating surface, not a marketing page.

- Organize the product around user workflows, not file types or implementation modules.
- Keep the current scientific language: INP, HKL, Yobs, Ycalc, Ydiff, XRD, ND, CIF, TOPAS, OriginPro.
- Show cause, state, and next action together. Logs remain evidence, not the primary feedback channel.
- Use tables, inspectors, and plots as first-class surfaces. Avoid decorative cards, gradients, glass effects, and large empty hero areas.
- Preserve every scientific computation and export format. The redesign changes presentation and interaction only.
- The application generates and inspects files only. It never asks for a TOPAS executable and never starts a TOPAS process.
- Prefer native Qt behavior, system themes, keyboard operation, and high-DPI scaling over custom visual effects.
- Make incomplete data inspectable. Never hide duplicate, missing, or invalid candidates merely to make the interface look clean.

## 2. Colors

Use semantic `QPalette` roles where possible. The hex values below are the light-theme reference values and the fallback for explicit state styling. A dark theme is not part of the first implementation phase; Windows high-contrast and system palette compatibility are required.

| Role | Token | Light reference | Usage |
| --- | --- | --- | --- |
| Window | `--surface-window` | `#F4F6F8` | Application shell and navigation rail |
| Panel | `--surface-panel` | `#FFFFFF` | Workspace, inspector, data table |
| Sunken | `--surface-sunken` | `#EEF2F6` | Read-only fields, filters, secondary toolbar |
| Canvas | `--surface-canvas` | `#FCFDFE` | Plot and diagnostics background |
| Selection | `--surface-selection` | `#E4ECFF` | Selected row and current workflow step |
| Text primary | `--text-primary` | `#172033` | Main labels and values |
| Text secondary | `--text-secondary` | `#536174` | Helper text, metadata, inactive navigation |
| Text inverse | `--text-inverse` | `#FFFFFF` | Filled primary action text |
| Border subtle | `--border-subtle` | `#D6DDE7` | Dividers and table grid |
| Border strong | `--border-strong` | `#9AA8BA` | Active inspector edge and grouped controls |
| Primary action | `--action-primary` | `#2457C5` | One contextual primary action per view |
| Primary hover | `--action-hover` | `#1C46A0` | Hover state |
| Primary pressed | `--action-pressed` | `#173A86` | Pressed state |
| Focus | `--state-focus` | `#2F6FED` | 2 px keyboard focus outline |
| Success | `--state-success` | `#237A3B` | Complete, generated, exported |
| Warning | `--state-warning` | `#A85D00` | Incomplete inputs and recoverable issues |
| Error | `--state-error` | `#B42318` | Failed operation and invalid source |
| Duplicate | `--state-duplicate` | `#6857A6` | Non-canonical candidate |
| Neutral | `--state-neutral` | `#667085` | Not started, empty, unavailable |

Plot palette:

| Series | Token | Value | Encoding |
| --- | --- | --- | --- |
| Observed | `--plot-observed` | `#1F5A94` | Small open circles |
| Calculated | `--plot-calculated` | `#D55E00` | Solid line |
| Difference | `--plot-difference` | `#168B52` | Thin solid line with offset label |
| Phase ticks | `--plot-phase-*` | Okabe-Ito-derived sequence | Separate tick rows plus direct phase labels |

Color rules:

- Never use color as the only state carrier. Pair it with text and, where useful, a simple vector icon.
- Selection is always `--surface-selection`; recommendation and checkbox state remain independent.
- Primary blue is for the current next action, not for every button.
- Warning orange is not used for calculated data. Error red is reserved for failures.
- Data lines must maintain at least 3:1 contrast against the canvas; normal text must maintain 4.5:1.

## 3. Typography

Use fonts already available on the platform. Do not add a web-font or runtime font dependency.

| Level | Token | Windows family | Size | Weight | Usage |
| --- | --- | --- | --- | --- | --- |
| Workspace title | `--type-title` | Segoe UI Variable / Qt system | 15 pt | 600 | Active workflow name |
| Section title | `--type-section` | Segoe UI Variable / Qt system | 11 pt | 600 | Panel and inspector headings |
| Body | `--type-body` | Segoe UI Variable / Qt system | 10 pt | 400 | Labels, descriptions, controls |
| Label | `--type-label` | Segoe UI Variable / Qt system | 9 pt | 600 | Field labels, column headers |
| Caption | `--type-caption` | Segoe UI Variable / Qt system | 9 pt | 400 | Helper text and timestamps |
| Data | `--type-data` | Cascadia Mono / Consolas / Qt monospace | 9.5 pt | 400 | Paths, phase counts, numeric columns |
| Plot | `--type-plot` | DejaVu Sans / Matplotlib default | 9-10 pt | 400 | Axes, legend, annotations |

Typography rules:

- Use sentence case. Preserve established scientific abbreviations exactly.
- Use tabular or monospace figures for numerical table columns and progress counts.
- Long paths elide in the middle and expose the full value through tooltip, copy, and reveal actions.
- Do not use all-caps section labels, decorative display fonts, or letter-spaced headings.

## 4. Spacing and Layout

Qt logical pixels follow a 4 px base scale.

| Token | Value | Usage |
| --- | --- | --- |
| `--space-1` | 4 px | Icon-to-label and compact gaps |
| `--space-2` | 8 px | Control groups and table cell padding |
| `--space-3` | 12 px | Form rows and toolbar groups |
| `--space-4` | 16 px | Panel inset |
| `--space-6` | 24 px | Section separation |
| `--space-8` | 32 px | Major workspace separation |
| `--control-height` | 32 px | Standard desktop controls |
| `--row-height` | 30 px | Default dense table row |
| `--rail-width` | 208 px | Workflow navigation rail |
| `--inspector-width` | 360 px | Candidate/details inspector |
| `--activity-height` | 220 px | Expanded activity drawer |
| `--window-preferred` | 1500 × 900 | Default launch size |
| `--window-minimum` | 1100 × 720 | Smallest supported layout |

Adaptive layout:

- At 1360 px and above, show navigation rail, work area, and plot/inspector side by side.
- From 1100-1359 px, collapse the navigation rail and allow the plot to occupy a lower split pane.
- The Batch & Reports workspace gives the candidate table the full central width; the selected candidate opens in a right inspector.
- Splitter positions persist per workspace. The activity drawer is collapsed by default and remembers its last height.
- No primary table is constrained to the old 560 px left pane.

## 5. Depth

Use boundaries and spacing, not shadows, to communicate hierarchy.

| Token | Value | Usage |
| --- | --- | --- |
| `--depth-shell` | Native window surface | App background |
| `--depth-panel` | 1 px `--border-subtle` | Workspace and inspector boundary |
| `--depth-active` | 2 px leading `--action-primary` | Active workflow and selected inspector |
| `--depth-overlay` | Native Qt dialog/tool window | File chooser and destructive confirmation |

Rules:

- No decorative drop shadows, glass blur, gradient border, or floating card grid.
- Use at most three simultaneous surface levels: shell, panel, overlay.
- Use splitters only between resizable work surfaces, never between simple form groups.

## 6. Components

### Application shell

- `CommandBar`: Open INP, Scan folder, Recent, current project path, and application menu.
- `WorkflowRail`: Prepare INP, Analyze refinement, Batch & Reports. Each item shows `not started`, `ready`, `warning`, or `complete` text/icon state.
- `WorkspaceHeader`: title, sample/method context, issue count, and one primary action.
- `ActivityDrawer`: structured jobs and errors with timestamps; full log text is available on demand.
- `StatusBar`: current sample, axis type, phase count, and active job progress.

### Path field

- Visible label, elided path, Browse action, and overflow actions: Copy path, Reveal in Explorer, Clear.
- Read-only state is visually different from disabled state.
- Invalid paths show a cause and recovery action next to the field; no generic modal is required.

### Workflow stepper

- Represents the sequence: Source → Phases → Profiles → Review → Export.
- Running the generated INP in TOPAS is an external boundary shown as guidance, not as a clickable application step.
- Completed steps remain revisitable. Future steps are disabled with an explanation, not hidden.
- The current step owns the primary action; secondary actions move to a compact toolbar or overflow menu.

### Data grid

- Full column names; no `Sel.`, `Rec.`, `Ph.`, or `Dup.` abbreviations.
- Sticky/locked identity columns: Select, Sample, Method, Variant, Status.
- Filters: sample, method, status, recommendation, duplicate, and free-text path search.
- Row selection opens the inspector. Batch checkboxes select work items. These states never share the same visual indicator.
- Header supports sorting. Column visibility and widths persist.
- More than 50 rows requires model/view virtualization (`QTableView` + model), not `QTableWidget` row creation.

### Action bar

- One filled primary action, up to two visible secondary actions, and an overflow menu for the rest.
- Export variants live in a split button/menu: CSV, merged CSV, OriginPro, report.
- Disabled actions include a tooltip explaining the unmet prerequisite.
- Busy actions disable duplicate submission and show progress immediately.

### Plot workbench

- Modes: Plot, Data, Diagnostics.
- Plot toolbar: pan, zoom, reset, copy coordinates, export.
- Empty state names the next action: “Load a complete refinement to preview Yobs, Ycalc, Ydiff, and phase ticks.”
- Legend stays close to the data; phase rows use direct labels.
- Diagnostics summarizes source consistency and missing inputs when available. It does not invent scientific conclusions.

### Candidate inspector

- Displays full INP path, profile paths, method, variant, axis, phase file coverage, duplicate origin, and issues.
- Offers contextual actions: Load in Analyze, Reveal files, Copy summary.
- Incomplete and duplicate candidates remain inspectable.

### Job row

- Shows action, candidate, progress, elapsed time, destination, and final result.
- Batch operations provide progress and cancellation between candidates.
- Failures remain in the job list with cause and Retry/Reveal log actions.

## 7. Interaction and Accessibility

State model:

`empty → ready → busy → complete | warning | error`

- `Analyze INP` requires an existing `.inp` path.
- `Generate multi-phase INP` requires successful analysis and at least one phase.
- After generation, show the output path and the instruction to run it externally; do not expose an executable selector or launch action.
- `Load & Clean` requires two valid profile files and at least one available phase mapping.
- Plot and export actions require a loaded dataset; they are disabled before that state.
- Batch actions require at least one checked, complete, non-duplicate candidate.
- Generate report shows its candidate scope before starting.

Feedback:

- Use inline field errors for input problems, a workspace issue summary for multiple failures, and the Activity drawer for technical detail.
- Every long-running operation provides immediate busy state, determinate progress where count is known, and a final success/error summary.
- Errors state cause and recovery: which file/candidate failed and what the user can do next.
- Empty states distinguish “not scanned,” “scan returned zero candidates,” and “filters hide all candidates.”

Keyboard and accessibility:

- Tab order follows visual order; every action is keyboard reachable.
- `Ctrl+O`: Open INP. `Ctrl+Shift+O`: Scan folder. `Ctrl+Enter`: run the contextual primary action. `Ctrl+L`: toggle Activity drawer. `F6`: cycle major panes.
- Visible 2 px focus outline uses `--state-focus` and remains visible in scroll areas.
- Table selection supports arrows, Shift, Space for checkbox toggle, Enter for inspector/load context.
- Status never relies on color alone. Icons are consistent Qt/vector assets with accessible names.
- Respect system font scaling, high-DPI scaling, and Windows high-contrast palettes.
- Do not steal focus for toast/status updates. Modal dialogs are reserved for destructive confirmation or actions that cannot continue inline.

Motion:

- Use 120 ms for hover/press feedback and 180 ms for drawer/panel transitions.
- Use only restrained native/layout transitions; no decorative entrance animation.
- Disable non-essential animation when reduced-motion settings are detected or remote-desktop performance is constrained.
