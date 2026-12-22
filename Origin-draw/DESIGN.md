# Origin Total Scattering GUI Design System

## 1. Atmosphere & Identity

The interface feels like a quiet scientific workbench: warm paper surrounds a neutral, publication-ready plot area. Its signature is the contrast between pencil-brown controls and white scientific previews. Decoration never competes with data, paths, validation results, or Origin export status.

## 2. Color

| Role | Token | Value | Usage |
|---|---|---:|---|
| Surface/primary | `surface.primary` | `#FDFCF5` | Window background |
| Surface/secondary | `surface.secondary` | `#F6F4EA` | Log and status regions |
| Surface/elevated | `surface.elevated` | `#FFFFFF` | Preview and input surfaces |
| Surface/inset | `surface.inset` | `#E8E4D9` | Read-only text and disabled controls |
| Text/primary | `text.primary` | `#4A3B32` | Titles, body text, button labels |
| Text/secondary | `text.secondary` | `#6F6258` | Hints and secondary status |
| Border/default | `border.default` | `#8D7B68` | Dividers and input borders |
| Border/strong | `border.strong` | `#5D4037` | Focused regions |
| Accent/primary | `accent.primary` | `#8FB8CA` | Primary action |
| Accent/hover | `accent.hover` | `#7AA3B5` | Primary action hover |
| Accent/secondary | `accent.secondary` | `#9EBC9A` | Preview and verification actions |
| Focus | `focus` | `#2D6F8A` | Keyboard focus |
| Status/success | `status.success` | `#4E7A4A` | Completed operations |
| Status/warning | `status.warning` | `#9A6817` | Recoverable warnings |
| Status/error | `status.error` | `#A23E48` | Errors |

Rules:

- GUI colors come from this table; plot colors remain owned by `origin_total_scattering.PALETTE`.
- Accent colors communicate interaction or state, never decoration.
- Scientific preview images keep their exported background and are not recolored by the GUI.

## 3. Typography

| Level | Font | Size | Weight | Usage |
|---|---|---:|---|---|
| Title | Microsoft YaHei UI | 18 pt | Bold | Application title |
| Section | Microsoft YaHei UI | 11 pt | Bold | Group labels |
| Body | Microsoft YaHei UI | 10 pt | Regular | Forms and actions |
| Caption | Microsoft YaHei UI | 9 pt | Regular | Hints and status |
| Log | Consolas | 9 pt | Regular | Paths and logs |

`Segoe UI` and `Cascadia Mono` are acceptable Windows fallbacks. Use at most the UI and mono families. Unicode body text must remain at least 10 pt.

## 4. Spacing & Layout

All spacing is based on 4 px.

| Token | Value | Usage |
|---|---:|---|
| `space.1` | 4 px | Inline control separation |
| `space.2` | 8 px | Form row spacing |
| `space.3` | 12 px | Compact group padding |
| `space.4` | 16 px | Standard panel padding |
| `space.6` | 24 px | Major region separation |
| `space.8` | 32 px | Page-level separation |

Character widths are file-level tokens because ttk form widths are font-relative:

| Token | Value | Usage |
|---|---:|---|
| `width.path` | 58 | Export path fields |
| `width.preview-kind` | 40 | Preview data-type selector |
| `width.mode` | 16 | Mode selectors |
| `width.sample-map` | 64 | Sample mapping editor |

- Default window: 1260 x 820; minimum: 1040 x 780.
- The main surface is a single export workflow, with no navigation layer when there is only one workflow.
- Controls expand horizontally before labels or action buttons are allowed to clip.

## 5. Components

### Path field

- Structure: label, expanding entry, text button.
- Variants: input directory, output project, preview directory.
- States: default, focus, disabled, error.
- Accessibility: descriptive label and visible keyboard focus.

### Action button

- Primary: generate Origin project.
- Secondary: generate preview, compare preview with export.
- States: default, hover, pressed, focus, disabled.
- All action buttons are disabled while the single Origin worker is busy and restored together when it finishes.

### Preview selector

- Structure: friendly data-type combobox and image surface.
- The image surface always uses `surface.elevated` with a `border.default` one-pixel boundary.
- Empty and missing-file states clear any stale image before showing text.
- The image preserves aspect ratio and refits when the preview surface changes size.

### Sample label table

- Structure: detected sample name, file count with data types, editable final label, restore-default action, and one inline status line per row.
- States: unscanned, valid, stale, blocking error, non-blocking warning.
- Empty labels are blocking row errors; duplicate labels are warnings and keep the generate action available.
- Directory changes mark scanned rows stale until the user scans again.

### Log panel

- Structure: heading, read-only monospaced text, vertical scrollbar.
- The application temporarily enables the text widget only while appending or clearing.
- Detailed diagnostics stay in the log; modal errors remain concise.

### Status bar

- Structure: single-line status label below the log.
- Variants: ready, working, success, warning, error.
- Status text is supplementary and never the only error feedback.
- Success, warning, and error variants use the corresponding Section 2 status tokens.

## 6. Motion & Interaction

- Tkinter state changes are immediate; no decorative animation is introduced.
- One daemon worker executes all Origin jobs serially; it never runs two Origin sessions concurrently.
- Worker completion is scheduled back through Tk `after`; widget changes and dialogs run only on the Tk thread.
- Every ttk button has distinct hover, pressed, focus, and disabled styling.
- Preview resize is debounced with `after_idle` so repeated configure events do not thrash image decoding.
- Dialogs interrupt only when the user must acknowledge completion, warning, or failure.
- Full tracebacks are written to the log and never displayed in message boxes.
- The Windows launcher always selects CPython 3.12 explicitly. Before creating the Tk root or calling Origin, the entry point records the exact Python version and `sys.executable` in the startup window and rejects non-3.12 or non-64-bit runtimes there. This early failure uses console text rather than a modal dialog because no Tk root exists yet.

## 7. Depth & Surface

Use tonal shifts plus one-pixel borders. The primary warm-paper surface, secondary paper surface, and white preview surface establish hierarchy without shadows. Borders are reserved for inputs and the preview boundary. Do not introduce gradients, shadows, pill-shaped controls, or decorative cards.
