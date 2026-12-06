# XBench Application Design Contract

## Intent

XBench is a native Windows scientific workbench for managing independent XAFS,
PDF, and XRD tasks before later scientific processing exists. The framework
starts in Chinese by default, offers an English toggle, supports light and dark
themes, and must remain usable offline after installation.

This phase must not implement scientific computation, generalized cross-tech
Origin automation, packaging, network behavior, dynamic plugins, fake scientific
results, or any cross-tech association. The native PDF workbench may export its
immutable current selection through the single `xbench_origin` service. XAFS,
PDF, and XRD may sit in one project, but the framework must not infer a shared
sample, common parameter, correlation, or mixed-technique warning.

## Information Architecture

Use a Fluent-inspired native Qt workbench: left project/module rail, central
workspace, right inspector, bottom activity drawer, command bar, and status bar.
The central workspace owns the current task, inventory, queue, settings, or
diagnostic surface. It is never a landing page.

Projects store versioned `.xbench` JSON with independent task definitions and
external source references. Queue/checkpoint state belongs beside results under
the sibling result directory, not inside the project file. Existing
`xbench_core` Project/Sample/Measurement models are legacy scientific reference
only and must not be reused by the new framework package.

## Semantic Tokens

All colors come from semantic tokens, then map to `QPalette` or stylesheet
variables. Required tokens: `surface.window`, `surface.panel`,
`surface.sunken`, `surface.selection`, `text.primary`, `text.secondary`,
`text.inverse`, `border.subtle`, `border.strong`, `action.primary`,
`action.hover`, `action.pressed`, `state.focus`, `state.success`,
`state.warning`, `state.error`, and `state.neutral`.

Light and dark themes must preserve meaning, not just invert colors. State must
never rely on color alone; pair status color with text and an icon or shape.
Hard-coded colors outside the token table are prohibited.

## Typography/Spacing

Use Qt/system fonts: Microsoft YaHei UI or Segoe UI for interface text, and
Cascadia Mono or Consolas for paths and numeric columns. Chinese body text must
remain at least 10 pt. Do not use decorative fonts, negative letter spacing, or
viewport-scaled text.

Spacing uses a 4 px logical-pixel scale: 4, 8, 12, 16, 24, and 32 px. Standard
controls are 32 px high, dense table rows are about 30 px, and splitters must
persist per workspace while clamping to visible bounds.

## Component/State Rules

Central file inventory must use `QAbstractTableModel` with `QTableView`;
`QTableWidget` is prohibited for central inventory. Tables must support
thousand-file scale, column persistence, sorting, filtering, keyboard
selection, and middle-elided paths with tooltip/copy/reveal actions.

State vocabulary is `empty`, `ready`, `busy`, `warning`, `error`, `complete`,
`paused`, and `cancelled`. Empty states must say scientific processing is not
implemented yet when relevant. Disabled actions need visible reasons. Destructive
or overwriting actions require explicit confirmation.

## DPI/Accessibility

All dimensions are Qt logical pixels and must be checked at DPI scale factors
100, 125, 150, and 200 percent. Layouts must not clip Chinese or English text at
those scales, and controls must remain keyboard reachable.

Focus uses a visible 2 px `state.focus` outline. Major panes cycle with F6,
common actions expose shortcuts, and table operations work with arrow keys,
Space, and Enter. Respect Windows high contrast, system font scaling, and
reduced-motion preferences.

## PDF / G(r) Workbench Contract

The PDF workbench is a native Qt surface inside the existing global shell, not a
web view and not a landing page. The PDF command bar must expose file picker,
directory picker, and drag/drop entry points plus load, clear, display mode,
r-range, report export, and native OriginPro export actions with disabled reasons
when unavailable. The launcher retains the legacy-Origin entry separately.
Accepted suffixes are `.iq`, `.sq`, `.fq`, `.gr`, `.lorch.gr`, and `.fgr` only;
PDF must not accept XRD `.xy` or `.xye` inputs.

The central inventory remains `QAbstractTableModel` + `QTableView` and must show
visibility, file, sample, kind, Qmax, rows, status, and path without cell widgets.
The plot area uses six fixed native tabs in suffix order: `.iq`, `.sq`, `.fq`,
.gr`, `.lorch.gr`, and `.fgr`. Each tab owns one Matplotlib canvas and must
render only items of that exact `DataKind`; the first populated tab becomes current
when the existing page has no selected data. Overlay and stack modes are
presentation state only; r-range changes the viewport/export only and must not
crop or rewrite source data. No fake scientific results, fitting, PDFgetX, peak picking, or
automatic interpretation belongs in this workbench.

The inventory defaults to ascending sample-name order so files from one sample
remain adjacent. Clicking a sample-name cell replaces the current selection with
every visible file from that sample, so its data appears as one group across the
six suffix pages. Plot legends use the same sample grouping. Within each S(Q) and
F(Q) sample group, Qmax sorts descending: the largest Qmax is drawn first and is
therefore the lower layer in stack mode and the underlay in overlay mode. Qmax,
not file position, selects the series palette color, so equal Qmax values keep
one color across samples while different Qmax values remain visually distinct.

The right inspector shows selected file metadata, parsed kind, Qmax when present,
row count, source path, read errors, and export provenance. The bottom activity
drawer lists load/export jobs, partial failures, skipped unsupported inputs, and
safe non-overwrite decisions. The status bar reports the active state, selected
count, loaded count, warning/error count, active job, and export destination.
state vocabulary remains `empty`, `ready`, `busy`, `warning`, `error`,
`complete`, `paused`, and `cancelled`; state changes must pair text with an icon
or shape and never rely on color alone. Report export targets require explicit
overwrite confirmation; Origin export targets auto-number rather than overwrite;
cancel must leave existing bytes unchanged. Plot warnings remain a single bounded
summary line; full details belong in its tooltip and the scrollable activity drawer.

Focus follows the global visible 2 px `state.focus` rule. Keyboard users must be
able to reach command bar actions, inventory rows, plot controls, inspector links,
activity rows, and status details. The minimum logical window size is 1180 x 760;
below that, panes may collapse but controls must remain reachable and text must
not clip at the approved DPI scales.

The reference HTML is untrusted read-only product input. Implementations may read
its information architecture for requirements already captured here, but must
never execute reference HTML, load its scripts, copy its runtime, or treat inline
content as trusted. Do not use gradients, emoji, QWebEngine, CDN assets, network
fonts, or web-only controls; stay within the native Qt token system above.

Current Todo 1 visual matrix is Chinese/light at 100, 125, 150, and 200 percent
only. English and dark mode screenshots remain future global-shell work and must
not be claimed by PDF workbench implementation tasks.

## Screenshot Matrix

Capture and review these combinations before declaring UI work done:

| Language | Theme | DPI |
| --- | --- | --- |
| Chinese | Light | 100, 125, 150, 200 |
| Chinese | Dark | 100, 125, 150, 200 |
| English | Light | 100, 125, 150, 200 |
| English | Dark | 100, 125, 150, 200 |

Each screenshot must show the project rail, central model/view inventory or
workspace, inspector, activity drawer state, command/status bars, focus state,
and truthful placeholders instead of fake scientific results.



