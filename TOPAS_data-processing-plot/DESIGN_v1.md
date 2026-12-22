# TOPAS Multi-Phase GUI Design System (v1 archive)

## 1. Principles

This application is a neutral scientific desktop tool: dense, plain, and audit-friendly. The signature is a split command bench: left-side file controls, status tables, and logs drive a right-side Rietveld plot preview. Preserve the operating-system Qt look unless a token below is required for a state; avoid branding, decorative gradients, and marketing-style spacing.

- Keep data and paths visible. Long INP, profile, HKL, and export paths may be truncated by the native control, but never replaced by decorative labels.
- Make every batch/refinement state explicit in text first, color second.
- Favor stable table layouts over cards. Candidate rows, phase rows, logs, and summaries are the primary information surfaces.
- Use existing workflow language: INP, Phases / HKL, Clean / Plot, Preview Plot, Export CSV, X + Yobs, Yobs + Ycalc + Ydiff.

## 2. Colors

The current GUI uses the platform Qt palette and Matplotlib defaults. These tokens document the allowed additions for folder scanning while keeping that neutral base.

| Role | Token | Value | Usage |
| --- | --- | --- | --- |
| Surface window | `--surface-window` | Qt `Window` | Main window, tab pages, splitter panes |
| Surface base | `--surface-base` | Qt `Base` | Text edits, line edits, table viewport |
| Surface alternate | `--surface-alternate` | Qt `AlternateBase` | Alternating table rows when enabled |
| Surface selected | `--surface-selected` | Qt `Highlight` | Selected table rows and active tab focus |
| Text primary | `--text-primary` | Qt `WindowText` / `Text` | Labels, table text, button text |
| Text muted | `--text-muted` | Qt `PlaceholderText` / disabled text | Notes, disabled controls, secondary counts |
| Border default | `--border-default` | Qt native frame | Group boxes, inputs, table grid |
| Focus ring | `--state-focus-ring` | Qt `Highlight` | Keyboard focus outline and active table cell |
| Status complete | `--state-complete` | #2E7D32 | Complete candidate, phase HKL found |
| Status incomplete | `--state-incomplete` | #B26A00 | Candidate missing required profile/HKL files |
| Status duplicate | `--state-duplicate` | #6A5ACD | Non-canonical duplicate alternative |
| Status recommended | `--state-recommended` | #1565C0 | Canonical recommendation and recommended checkbox |
| Status empty | `--state-empty` | #5F6368 | Empty scan results and no HKL/profile found |
| Status error | `--state-error` | #B3261E | Invalid folder, load failure, batch failure |
| Plot observed | `--plot-observed` | Matplotlib `C0` | Yobs markers copied from the generated figure |
| Plot calculated | `--plot-calculated` | Matplotlib `C1` | Ycalc line copied from the generated figure |
| Plot difference | `--plot-difference` | Matplotlib `C2` | Ydiff line copied from the generated figure |

Color rules:
- `--state-complete`, `--state-incomplete`, `--state-duplicate`, `--state-recommended`, `--state-empty`, and `--state-error` may tint table foreground text, small status chips, and inline summary labels only.
- Selection always uses `--surface-selected`; do not invent a separate selected-row color.
- Disabled controls use the native disabled palette plus `--text-muted`; do not encode disabled with low-contrast custom colors.

## 3. Typography

The GUI uses Qt's default application font. Do not set a global custom font unless the whole application adopts it.

| Level | Token | Size | Weight | Usage |
| --- | --- | --- | --- | --- |
| Window title | `--type-window-title` | Native title bar | Native | OS-managed title "TOPAS Multi-Phase HKL & Rietveld Plotter" |
| Group title | `--type-group-title` | Qt group box default | 600/native | Numbered groups such as "1. TOPAS input" |
| Label | `--type-label` | Qt label default | 400/native | Form labels and table headers |
| Body | `--type-body` | Qt default | 400/native | QTextEdit summaries, logs, notes |
| Numeric/table | `--type-table` | Qt default | 400/native | Candidate rows, phase counts, reflection counts |
| Plot text | `--type-plot` | Matplotlib default | 400/native | Axis labels, legend, phase annotations |

Typography rules:
- Keep body and table text at native size; the application is a desktop data tool, not a poster.
- Use plain sentence case for buttons and labels.
- Status words must be short and scannable: `complete`, `incomplete`, `duplicate`, `recommended`, `empty`, `error`.

## 4. Spacing

The current layout relies on Qt layout defaults. Use a 4 px base only when explicit margins or fixed dimensions are needed for the new folder tab.

| Token | Value | Usage |
| --- | --- | --- |
| `--space-1` | 4 px | Icon/text gap, compact cell padding |
| `--space-2` | 8 px | Button groups, row gaps, status chip padding |
| `--space-3` | 12 px | Form row spacing and inline action separation |
| `--space-4` | 16 px | Group box inner padding when overriding Qt defaults |
| `--space-6` | 24 px | Separation between table and action row |
| `--left-pane-width` | 560 px | Existing splitter left pane baseline |
| `--right-pane-width` | 820 px | Existing splitter plot pane baseline |
| `--window-width` | 1380 px | Existing startup width |
| `--window-height` | 900 px | Existing startup height |
| `--log-min-height` | 190 px | Existing log panel minimum height |
| `--plot-aspect` | 9:6 | Existing Matplotlib canvas figure ratio |

Layout rules:
- Preserve the horizontal splitter: controls on the left, plot preview on the right.
- Folder scan belongs as a peer tab in the left tab widget, not as a modal workflow.
- Tables stretch important path/name columns and keep checkbox/status columns narrow and stable.
- Do not place cards inside group boxes. Use `QGroupBox`, `QTableWidget`, `QTextEdit`, and action rows.

## 5. Depth

Strategy: native Qt frames and borders only.

| Token | Value | Usage |
| --- | --- | --- |
| `--depth-native-frame` | Qt native frame | Group boxes, text edits, line edits, table viewport |
| `--depth-splitter` | Qt native splitter handle | Left/right pane separation |
| `--depth-table-grid` | Qt native table grid | Candidate and phase inventory tables |
| `--depth-dialog` | Qt native dialog elevation | File choosers and critical/information messages |

Depth rules:
- Do not add custom shadows.
- Do not wrap tab content in decorative cards.
- Inline error/empty states stay inside the tab surface or table area; modal dialogs remain reserved for existing critical event boundaries and final export summaries.

## 6. Components

### Main Window
- **Structure**: `QMainWindow` with menu, left/right `QSplitter`, left `QTabWidget`, log under tabs, right plot toolbar and `MplCanvas`.
- **Spacing**: `--left-pane-width`, `--right-pane-width`, `--log-min-height`.
- **States**: startup empty inputs, loaded INP, loaded profile/reflections, plot preview ready.

### Input Forms
- **Structure**: `QGroupBox` containing `QGridLayout` or `QFormLayout`, `QLabel`, `QLineEdit`, browse/action `QPushButton`.
- **Variants**: INP file, output folder, TOPAS executable, profile files, plot options.
- **States**: default, focus, disabled, error.
- **Accessibility**: labels must remain adjacent to their fields; tab order follows visual top-to-bottom order.

### Action Buttons
- **Structure**: text `QPushButton` in horizontal rows.
- **Variants**: browse, analyze, generate, launch, discover, load, export, preview.
- **States**: default, focus, disabled, error-boundary result.
- **Rules**: disable unavailable actions instead of allowing avoidable errors. Keep destructive or write actions text-explicit: "Export CSV", "Batch export CSV".

### Phase Table
- **Structure**: `QTableWidget` with columns `#`, `Phase`, `Space group`, `Expected HKL file`, `Status`, `Reflections`.
- **States**: `complete` maps to existing text `found`; `incomplete` maps to existing text `not found`; `error` maps to reflection count `?`.
- **Rules**: phase name and expected HKL path stretch; index is centered.

### Folder Scan Tab
- **Structure**: root chooser row, Scan button, inventory summary, candidates table, action row.
- **Columns**: `Select`, `Recommended`, `Sample`, `Method`, `Variant`, `Status`, `Phases`, `Duplicate`, `INP`.
- **Folder-tab tokens/states**:
  - `complete`: all declared profile files and phase HKL files exist; status text `complete`; token `--state-complete`.
  - `incomplete`: candidate remains visible but lacks required files or phase mapping; token `--state-incomplete`.
  - `duplicate`: non-canonical duplicate remains visible and unchecked by recommended selection; token `--state-duplicate`.
  - `recommended`: canonical row for one sample/method; recommended column checked; token `--state-recommended`.
  - `selected`: user-selected table row; native `--surface-selected`, independent of recommendation.
  - `disabled`: Load selected disabled unless exactly one row is selected; Batch export CSV disabled unless at least one checked row is complete.
  - `empty`: valid scan with zero candidates; table shows no rows and summary uses `--state-empty`.
  - `error`: invalid folder, scan exception, load failure, or batch failure; inline message uses `--state-error`.
  - `focus`: keyboard focus on root field, table, checkboxes, or action buttons uses `--state-focus-ring`.
- **Rules**: never hide incomplete or duplicate rows; explain each non-complete state in tooltip or status reason.

### Log and Summaries
- **Structure**: read-only `QTextEdit` for log, INP summary, and data summary.
- **States**: empty, populated, error text.
- **Rules**: use bracketed prefixes already present (`[OK]`, `[HKL]`, `[CSV]`, `[FIG]`) for event logs.

### Plot Canvas
- **Structure**: Matplotlib `Figure` copied into `MplCanvas`, with top/right ticks, minor ticks, unframed legend.
- **States**: empty before data load, preview ready after Load & Clean, error through existing message boundary.
- **Rules**: preserve observed marker style, calculated/difference lines, phase tick rows, and exported 9:6 figure feel.

## 7. Interaction & Accessibility

Interaction rules:
- Every actionable control must be keyboard reachable in visual order.
- `focus` is visible through the native Qt focus indicator or `--state-focus-ring`.
- Use `disabled` for impossible actions: no root selected, no scan results, multiple selected rows for one-click load, no complete checked rows for batch export.
- Error states must include the failing folder/candidate/action in text; do not rely on color alone.
- `empty` states must distinguish "not scanned yet" from "scan completed with no candidates".
- `recommended` is a suggestion, not a hidden filter. Users can select non-recommended rows for inspection when complete.
- `duplicate` rows remain selectable for inspection but are not included by Select recommended.
- `incomplete` rows remain visible and cannot be batch-exported.
- `complete` rows can be checked for batch export and loaded one at a time.
- `selected` row and checked row are different states; table selection drives Load selected, checkbox state drives Batch export CSV.

Accessibility rules:
- Status text must accompany every state color.
- Tooltips for incomplete, duplicate, and error rows must name the concrete issue.
- Maintain native contrast and platform focus behavior.
- Do not open one modal per batch item. Batch export reports one completion summary and writes detailed per-candidate results.
