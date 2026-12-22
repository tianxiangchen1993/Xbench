# TOPAS GUI Redesign Plan

> Planning artifact generated from a code audit, rendered-state review, Huashu-Design, and UI/UX Pro Max guidance.
> Scope: information architecture, visual system, interaction states, and implementation sequence. Scientific calculations and exports are unchanged.

## Outcome

Adopt **Direction A: Lab Console**. It combines Fathom-style scientific narrative with Pentagram/Swiss information architecture. The interface becomes a workflow-led scientific workbench while staying native to PyQt6.

The redesign is not a framework migration and does not need a new UI dependency. The largest structural change is replacing the narrow four-tab control column with a workflow rail and context-adaptive workspaces.

TOPAS execution is outside the application boundary. The redesigned GUI will not request a TOPAS executable path and will not launch a TOPAS process.

## Current-state audit

Evidence reviewed:

- `topas_multiphase_gui.py` and `topas_folder_tab.py`
- `README_TOPAS_MULTIPHASE_GUI.md`
- `DESIGN_v1.md`
- Rendered startup, populated folder scan, and loaded plot states in `_temp/`
- `topas_gui_errors.log`

| Finding | User impact | Redesign response |
| --- | --- | --- |
| Four tabs mix a single-refinement sequence with a separate batch entry mode | Users must infer workflow order and context switching | Three workflow destinations: Prepare INP, Analyze refinement, Batch & Reports |
| Left pane is capped at 560 px while Folder scan contains nine columns | Headers, values, and seven actions are compressed; the INP column is hidden | Batch table receives full central width with a separate details inspector |
| Every action has similar visual weight | Primary next step is unclear; export variants dominate the work surface | One primary contextual action, two secondary actions, remaining actions in menus |
| The plot is a blank white area before data load | No explanation of what is missing or how to continue | Designed empty/loading/error plot states with a direct next action |
| Log consumes a fixed lower pane | Technical detail competes with decisions and data | Collapsible Activity drawer with structured jobs, errors, and raw log access |
| Several main actions are enabled before prerequisites exist | The recorded `Load & Clean` blank-path attempt resolved to `.` and raised `PermissionError` | Explicit UI state machine and prerequisite-aware disabled actions |
| Folder selection, recommendation, and batch checkbox are three meanings in one table | Users can confuse “selected row” with “selected for export” | Row selection opens inspector; checkbox controls batch scope; recommendation is a badge |
| Folder status uses abbreviations and whole-row foreground colors | Dense rows are difficult to scan; color carries too much meaning | Full labels, dedicated status column, text/icon state, neutral row text |
| Batch/report loops have no surfaced progress or cancellation | Long work can look frozen and users cannot understand partial failure | Background job model, per-candidate progress, cancellation boundary, resumable result list |
| Long paths are only visible through fields/tooltips | Copying, locating, and comparing sources is slow | Reusable Path field with Copy and Reveal in Explorer actions |
| The current GUI asks for a TOPAS executable and exposes Launch TOPAS | Process launch is no longer part of the product workflow | Remove the executable field and launch action; show the generated INP path and external-run guidance instead |
| Window minimum and fixed pane strategy are brittle on 1366×768 and high DPI | Controls crowd or disappear at common laptop sizes | Adaptive split strategy and saved splitter positions |
| `topas_multiphase_gui.py` and `topas_multiphase_gui-new.py` are identical | Duplicate source creates maintenance ambiguity | Decide one canonical entry file before UI implementation; do not redesign both |

## Three design directions

### A. Lab Console — recommended

**Lineage:** Fathom scientific narrative + Pentagram/Müller-Brockmann information architecture.

- Cool neutral surfaces, one cobalt action color, explicit semantic states.
- Dense but calm grids; numeric alignment and scientific annotation carry the visual identity.
- Context-adaptive workspace: forms and plot for a single refinement, full-width grid and inspector for batch work.
- Minimal motion, native controls, strong keyboard and high-DPI behavior.

Best fit: daily research work, long sessions, reproducibility, mixed single/batch operations.

### B. Specimen Sheet — controlled alternative

**Lineage:** Kenya Hara emptiness + Takram diagrammatic restraint.

- Warm white surfaces, more breathing space, editorial summaries, lighter visual density.
- Excellent for reports and guided review; weaker for comparing many candidates at once.
- Would require aggressive progressive disclosure and therefore more navigation during expert work.

Best fit: presentation/review mode, not the default operating mode.

### C. Signal Room — exploratory alternative

**Lineage:** Field.io computational geometry + Territory Studio technical layering, stripped of neon/FUI decoration.

- Dark instrument-room surface, high-density telemetry, plot-forward composition.
- Visually distinctive, but higher contrast maintenance and weaker compatibility with native/high-contrast themes.
- Risks turning scientific evidence into cinematic decoration and increasing implementation effort.

Best fit: optional visualization mode after the core workbench is stable.

### Decision matrix

Scores are 1-5; weighted total is out of 5.

| Criterion | Weight | Lab Console | Specimen Sheet | Signal Room |
| --- | ---: | ---: | ---: | ---: |
| Workflow clarity | 30% | 5 | 4 | 3 |
| Dense scientific data | 25% | 5 | 2 | 4 |
| PyQt6 implementation fit | 20% | 5 | 4 | 2 |
| Accessibility/system themes | 15% | 5 | 4 | 3 |
| Scientific trust | 10% | 5 | 4 | 3 |
| **Weighted total** | **100%** | **5.00** | **3.50** | **3.05** |

## Information architecture

### Top level

1. **Prepare INP**
   - Source INP
   - Phase analysis
   - Multi-phase HKL generation
   - Generated INP location and external-run guidance
2. **Analyze refinement**
   - Profile sources
   - Phase/HKL mapping
   - Clean/load
   - Plot, data, diagnostics
   - Export
3. **Batch & Reports**
   - Scan root
   - Filter and inspect candidates
   - Select scope
   - Batch export or report
   - Job results

Global surfaces:

- Command bar: Open INP, Scan folder, recent locations, settings/menu.
- Activity drawer: jobs, errors, raw log.
- Status bar: current context and progress.

## Layout model

### Prepare INP

```text
┌ Command bar: Open INP | Scan folder | Recent | current path ───────────────┐
├──────────────┬─────────────────────────────────────┬────────────────────────┤
│ Workflow     │ Prepare INP                         │ Source / issue summary │
│              │                                     │                        │
│ ● Prepare    │ 1 Source                            │ INP metadata           │
│ ○ Analyze    │ [path field                     …] │ Axis                    │
│ ○ Batch      │                                     │ Declared outputs        │
│              │ 2 Detected phases                   │ Validation issues       │
│              │ [phase table                     ] │                        │
│              │                                     │                        │
│              │                   [Generate INP]    │                        │
├──────────────┴─────────────────────────────────────┴────────────────────────┤
│ Status: 3 phases detected | axis d-spacing                     Jobs 0     │
└────────────────────────────────────────────────────────────────────────────┘
```

### Analyze refinement

```text
┌ Command bar ────────────────────────────────────────────────────────────────┐
├──────────────┬──────────────────────────────┬───────────────────────────────┤
│ Workflow     │ Source and options           │ Plot | Data | Diagnostics     │
│              │                              │                               │
│ ✓ Prepare    │ Profile files                │ designed empty/loading state  │
│ ● Analyze    │ [X + Yobs]                   │ or Rietveld plot               │
│ ○ Batch      │ [Yobs + Ycalc + Ydiff]       │                               │
│              │                              │ direct phase labels            │
│              │ Phase coverage 3/3           │ pan/zoom/reset/export          │
│              │ Plot options                 │                               │
│              │             [Load & Clean]   │                               │
├──────────────┴──────────────────────────────┴───────────────────────────────┤
│ Activity drawer: collapsed; opens for progress/errors                      │
└────────────────────────────────────────────────────────────────────────────┘
```

### Batch & Reports

```text
┌ Command bar ────────────────────────────────────────────────────────────────┐
├──────────────┬─────────────────────────────────────────────┬───────────────┤
│ Workflow     │ Batch & Reports                             │ Inspector     │
│              │                                             │               │
│ ○ Prepare    │ Root [path field] [Scan]                    │ Candidate     │
│ ○ Analyze    │ Filters: method | status | sample | search  │ files         │
│ ● Batch      │                                             │ phase coverage│
│              │ [ ] Sample Method Variant Status Phases ... │ issues        │
│              │ [ ] ...                                     │ duplicate     │
│              │ [ ] ...                                     │               │
│              │                                             │ [Load Analyze]│
│              │ [Export ▾] [Generate reports]               │               │
├──────────────┴─────────────────────────────────────────────┴───────────────┤
│ Job progress: 7/12 | current candidate | Cancel after current              │
└────────────────────────────────────────────────────────────────────────────┘
```

## Core workflows

### Single-refinement happy path

`Open INP → automatic analysis → review phase coverage → generate patched INP if needed → run TOPAS externally → return and load profiles/HKL → review plot and diagnostics → export`

Rules:

- Opening a valid INP automatically analyzes it; do not require a redundant second click.
- If existing outputs are complete, offer “Continue to Analyze” instead of emphasizing regeneration.
- After generating an INP, show Copy path and Reveal in Explorer actions plus a short external-run instruction. Do not show a TOPAS executable field or launch button.
- Preserve every entered path and splitter position while navigating between steps.
- After Load & Clean, focus moves to the Plot workbench and announces the loaded sample/status.

### Folder/batch happy path

`Scan root → view summary and filters → inspect issues → select recommended complete candidates → choose batch action → monitor job → review successes/failures`

Rules:

- Scanning never auto-starts a write/export action.
- Recommended candidates are preselected only when complete and non-duplicate; the UI says why.
- Export scope is summarized before starting: count, formats, and destination.
- One failed candidate does not erase completed results. The final screen separates successes and failures.

### Recovery path

`Failure → inline cause → affected item highlighted → Retry/Edit/Reveal action → return to the same context`

Do not send expected validation failures only to the raw log.

## Screen specifications

### Prepare INP

- Primary action: Generate multi-phase INP, only when required and valid.
- Secondary: Re-analyze, Reveal generated INP.
- Phase table columns: index, phase, space group, expected HKL, state, reflections.
- Inspector: axis detection, declared outputs, source line metadata, issues.

### Analyze refinement

- Primary action: Load & Clean until loaded; Preview/refresh plot after loaded.
- Export moves to one menu with CSV, merged CSV, OriginPro bundle, figure.
- Plot options live in a compact collapsible group; defaults remain visible in summaries.
- Data and Diagnostics modes provide a table alternative to the plot.

### Batch & Reports

- Replace `QTableWidget` with `QTableView` + model before adding filters/progress.
- Full column labels: Select, Recommended, Sample, Method, Variant, Status, Phases, Duplicate, INP.
- Default visible columns: Select, Sample, Method, Variant, Status, Phases, Recommended.
- INP remains available in inspector and optional column, not hidden without replacement.
- Export variants use one split action; report generation is a separate primary/secondary action based on task context.

### Activity drawer

- Job groups: active, failed, completed.
- Raw log remains copyable and searchable.
- Opening an error focuses the related path, candidate, or workflow step.

## State and validation contract

| Action | Enabled when | Busy feedback | Completion |
| --- | --- | --- | --- |
| Analyze INP | Existing `.inp` path | Short inline busy state | Phase/axis summary or field error |
| Generate INP | Analysis valid, phase count > 0 | Button progress and Activity row | New path with Reveal/Open action |
| Load & Clean | Both profile files valid; usable phase mapping | Plot skeleton and disabled duplicate submit | Plot/data summary or targeted file error |
| Scan folder | Existing directory | Candidate count/progress | Candidate inventory or distinct empty state |
| Batch export/report | Checked complete non-duplicates | `n/N`, current item, cancel boundary | Success/failure list with destinations |
| Plot/figure export | Loaded plot exists | Short busy state | Output path with Reveal action |

## Plot and data guidance

- Preserve observed/calculated/difference semantics and phase tick rows.
- Use direct phase labels and a visible legend near the plot.
- Do not rely on blue/orange/green alone; markers, line styles, offsets, and labels carry meaning.
- The empty plot must explain the missing prerequisite.
- Provide exact-value access through the Data mode; the plot is not the only evidence surface.
- For 1,000+ visible points, keep Matplotlib rendering efficient and avoid per-point interactive widgets.
- Do not add 3D, gradients, animation, or decorative grid effects.

## Implementation sequence

### Phase 0 — Canonical state model

- Select `topas_multiphase_gui.py` as the canonical entry and remove/retire the identical `-new` copy only after explicit approval.
- Define workflow state and action prerequisites without changing scientific functions.
- Add one GUI smoke test for blank, valid-source, loaded, and failed states.

### Phase 1 — Shell and navigation

- Add Command bar, Workflow rail, Workspace header, Status bar, and collapsible Activity drawer.
- Move existing widgets into `QStackedWidget` workspaces without redesigning their internals yet.
- Persist current workspace and splitter sizes.

### Phase 2 — Single-refinement workflow

- Consolidate INP, phase mapping, profile sources, and plot options into the stepper model.
- Remove the TOPAS executable selector and Launch TOPAS action from the redesigned workflow.
- Apply prerequisite-aware enabled/disabled states.
- Introduce Path field and issue summary patterns.

### Phase 3 — Batch & Reports

- Replace the cramped table with a model/view data grid and filters.
- Add candidate inspector and explicit selection/recommendation semantics.
- Move batch work to a background worker with progress and cancellation between candidates.

### Phase 4 — Plot workbench

- Add Plot/Data/Diagnostics modes and Matplotlib navigation controls.
- Add empty/loading/error states and accessible series encoding.
- Consolidate figure and data export actions.

### Phase 5 — QA and polish

- Keyboard-only pass and focus-order correction.
- Windows scaling at 100%, 125%, 150%, and 200%.
- Layout checks at 1100×720, 1366×768, 1500×900, and 1920×1080.
- Windows high-contrast/system palette check.
- Long path, zero candidates, incomplete candidate, duplicate, partial batch failure, and large table scenarios.
- Verify no scientific output differs from the current implementation for the same fixtures.

## Acceptance criteria

- A first-time user can identify the next action without reading the raw log.
- A power user can complete the single-refinement path with the keyboard.
- No action that requires files is enabled with blank or invalid paths.
- No TOPAS executable selector or process-launch action is present.
- The Folder scan candidate table is readable at 1366×768 without hiding status or truncating every identity column.
- Selection, recommendation, and batch scope are visually and behaviorally distinct.
- All long-running tasks provide progress and preserve partial results.
- Plot empty/loading/error states are intentional; the canvas is never unexplained blank space.
- Status is never expressed by color alone; normal text contrast is at least 4.5:1.
- The UI remains crisp and operable at 200% Windows scaling.
- Existing CSV, merged CSV, OriginPro, report, and figure outputs remain scientifically identical.

## Explicit non-goals

- No migration away from PyQt6.
- No change to TOPAS parsing, cleaning, plotting calculations, or report contents.
- No TOPAS executable discovery, configuration, or process launch.
- No web frontend, cloud account, collaboration system, or telemetry.
- No decorative dark mode, animated dashboard, or new icon dependency in the first pass.
- No deletion of duplicate source files until the canonical entry is confirmed.
