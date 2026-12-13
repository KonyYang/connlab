---
name: ConnLab
description: Offline connector laboratory workbench for intake, precheck, LTR, and folder preparation
colors:
  canvas: "#f4f7fb"
  surface: "#fbfdff"
  surface-muted: "#e8eef6"
  ink: "#172033"
  ink-muted: "#647084"
  border: "#d8e0ea"
  primary: "#1f66d1"
  primary-strong: "#164aa3"
  action: "#2b56ca"
  action-hover: "#2147ac"
  action-paper: "#ffffff"
  action-muted: "#526071"
  action-border: "#bcc9dc"
  ready: "#0f8ea8"
  success: "#2f8f68"
  warning: "#9a641c"
  danger: "#c2413a"
  sidebar: "#eef4fb"
  sidebar-hover: "#e7f0fb"
  sidebar-active-border: "#bfd7f2"
typography:
  headline:
    fontFamily: "Aptos, Segoe UI, Microsoft YaHei, system-ui, sans-serif"
    fontSize: "24px"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "-0.02em"
  title:
    fontFamily: "Aptos, Segoe UI, Microsoft YaHei, system-ui, sans-serif"
    fontSize: "18px"
    fontWeight: 700
    lineHeight: 1.25
  body:
    fontFamily: "Aptos, Segoe UI, Microsoft YaHei, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.55
  label:
    fontFamily: "Aptos, Segoe UI, Microsoft YaHei, system-ui, sans-serif"
    fontSize: "12px"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "normal"
rounded:
  sm: "6px"
  control: "8px"
  md: "10px"
  lg: "16px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "24px"
  xxl: "32px"
components:
  button-primary:
    backgroundColor: "{colors.action}"
    textColor: "{colors.action-paper}"
    rounded: "{rounded.control}"
    padding: "0 14px"
    minHeight: "36px"
  button-secondary:
    backgroundColor: "{colors.action-paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "0 14px"
    minHeight: "36px"
  status-warning:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.warning}"
    rounded: "{rounded.sm}"
    padding: "4px 8px"
---

# Design System: ConnLab

## 1. Overview

**Creative North Star: "The Lab Ledger Workbench"**

ConnLab should feel like a disciplined lab ledger with modern workbench controls. It is not a landing page, not a developer console, and not an ERP menu maze. The interface should disappear into the work: import, review, precheck, register, preview, generate.

The system uses a low-saturation cool workbench palette because the physical scene is daytime laboratory administration on a Windows workstation. The palette should feel calm, clean, and operational, with enough contrast for dense project work. Color exists to signal state and action, not to decorate.

**Key Characteristics:**

- Left-navigation product shell, not a centered hero page
- Project-first workflow with visible status and next action
- Dense but readable tables, forms, and issue panels
- Restrained blue, cyan, green, warning, and danger state colors
- Familiar controls with consistent hover, focus, disabled, and error states

## 2. Colors

The palette is a restrained cool workbench system: pale blue-gray canvas, cold-white surfaces, blue primary actions, cyan ready states, green success states, and low-saturation warning/error colors.

### Primary

- Use action blue `#2B56CA` for the main step, with white text and `#2147AC` on hover.
- Keep shell navigation and unmigrated actions on their existing Workbench Blue palette.
- Use `#EDF3FF` for selected rows. Retain a visible identifier and programmatic selection.

### Secondary

- **Ready Cyan**: Used only for actionable ready states and informational status.
- **Confirmed Green**: Used only for completed, passed, or confirmed states.

### Tertiary

- **Warning Amber**: Used for warnings that require review but do not always block progress.
- **Blocker Red**: Used for failed or blocked states and destructive-risk warnings.

### Neutral

- **Cool Lab Canvas**: Main app background.
- **Cold White Surface**: Panels, inputs, and table surfaces.
- **Light Sidebar Layer**: Persistent navigation surface, kept lighter than content text and quieter than cards.
- **Blue Gray Divider**: Borders and separators.
- **Muted Ink**: Secondary labels, metadata, helper text.

### Named Rules

**The State Owns Color Rule.** Color is reserved for current selection, next action, and semantic state. Decorative color blocks are prohibited.

Use white for controls and dense data on the cool canvas. Use `#172033` for content,
`#526071` for secondary text, `#DCE3ED` for dividers and `#BCC9DC` for field borders.
Keep warning text on `#FFF6DF` in `#8A540D` and risk text on `#FFF0EE` in `#AD3834`.

## 3. Typography

**Display Font:** Aptos, Segoe UI, Microsoft YaHei, system-ui, sans-serif  
**Body Font:** Aptos, Segoe UI, Microsoft YaHei, system-ui, sans-serif  
Use tabular numerals for project IDs, counts and dates. Keep the same local sans stack.

**Character:** One pragmatic sans stack keeps the product familiar on Windows. It should support Chinese labels cleanly and keep dense data readable.

### Hierarchy

- **Headline** (700, 24px, 1.2): Page titles and major workbench headings.
- **Title** (700, 18px, 1.25): Panel titles, step titles, and section headers.
- Use 14px / 400 for form text and descriptions, 13px / 400 for dense data.
- Use 12px / 600 for table headers and labels and 600 for identifiers and actions.
- Keep the compact shell title. Reserve the headline size for standalone pages.

### Named Rules

**The No Display Font Rule.** Product labels, buttons, tables, and workflow steps use the same sans family. Decorative display type is prohibited.

## 4. Elevation

ConnLab uses tonal layering and borders first. Shadows may appear only for app shell separation or hover feedback, and must remain subtle. The product should feel stable, not floating.

### Shadow Vocabulary

- **Shell Lift** (`0 12px 32px rgba(31, 26, 15, 0.10)`): Reserved for the main shell or large elevated surface.
- **Interactive Lift** (`0 4px 12px rgba(31, 26, 15, 0.08)`): Optional hover response for clickable rows or panels.

### Named Rules

**The Flat By Default Rule.** Surfaces are flat at rest. Use borders and background tone before shadow.

## 5. Components

### Controls for Projects, Library and Report

The [shared controls](frontend/src/components/common/Actions.tsx) implement this scale in
[actions.css](frontend/src/components/common/actions.css). Match `extensions.controls` in
[DESIGN.json](DESIGN.json) when changing the scale. Dimensions are CSS pixels.

| Action size | Minimum height | Text / weight | Leading icon | Icon gap | Radius | Side padding |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Compact row or pager | 32 | 13 / 600 | 16 | 6 | 6 | 10 |
| Standard toolbar or form | 36 | 14 / 600 | 18 | 7 | 8 | 14 |
| Large standalone step | 40 | 14 / 600 | 18 | 8 | 8 | 16 |

- Give each independent group at most one filled primary button. Pair a leading
  [UiIcon](frontend/src/components/common/UiIcon.tsx) with a verb and object. Reuse
  the 24-unit grid, 1.8 stroke and current text color. Keep the label visible.
- In Report, keep project identity and Back in the shell. Put template, path disclosure
  and Word files in one row that stacks on small screens. Keep path detail accessible.
  Chapter numbers and names stay together with `aria-current` on the selected button.
  Below 761px use the labeled section picker. Show the chapter name once in navigation.
  Keep the editor heading accessible without reserving a second title row. Align the
  optional comparison action to the right and retain distinct field and group labels.
- Keep the existing save, convert and release conditions. Use the save disk, export file
  and review clipboard icons respectively. Indicate the applicable next step with one
  primary treatment. Unsaved work and blocked actions must remain clear in words.
- Projects uses the book icon for **Open library**. The plus icon and **Receive materials**
  belong inside Library. Use **Back** with the left arrow and **Refresh** with circular arrows.
  Keep Search secondary beside the magnifier field. Repeated pager commands can use text alone.
- Use a bordered white secondary control, quiet actions for repeated tasks, and a neutral
  trash icon with red hover and keyboard focus. Keep the existing confirmation and recovery path.
- Use an 8px gap within bars and 12px between related fields or regions. Align outer edges
  in one line where space allows. Wrap groups before truncating commands. Let full paths wrap.
- Focus uses a 2px action-blue outline with a 2px offset. Show selection, disabled and pending
  states without moving controls on hover. Explain blocked actions near the affected content.
  Keep errors actionable, remove duplicate warnings and keep routine success quiet.
- For dense tables, keep header height near 40px. Preserve specialized Matrix cells, native
  sorting controls, file tree disclosure and page-specific keyboard interaction.

### Chips

- **Style:** Small rectangular badge with semantic text and light tinted background.
- **State:** Use for workflow status, issue severity, and completion state.

### Cards / Containers

- **Corner Style:** Medium radius for panels (10px to 16px).
- **Background:** Cold White Surface on Cool Lab Canvas.
- **Shadow Strategy:** Flat by default, subtle hover only when clickable.
- **Border:** Blue Gray Divider border.
- **Internal Padding:** 16px to 24px depending on density.

### Inputs / Fields

- Match toolbar fields and selects to the 36px standard button with 8px corners and 14px text.
  Keep visible focus on the outer search field. Provide a persistent accessible name.
- **Error / Disabled:** Error text paired with border color and helper message.

### Navigation

- **Style:** Persistent left sidebar with top bar context.
- **Default:** Muted Ink text on a light blue-gray navigation layer.
- **Active:** Cold White Surface selected row with Workbench Blue text and pale blue border. Do not use thick side stripes.
- **Disabled:** Muted text and unavailable label for future items.

### Workflow Stepper

- **Style:** Sequential stages with status badge, next action, and blocking reason.
- **Behavior:** Only the active step expands into the action panel. Completed and blocked steps remain summarized.

## 6. Do's and Don'ts

### Do:

- **Do** use a left-navigation app shell with a top context bar.
- **Do** make every page answer current state, blocker, and next action.
- **Do** use tables or dense rows for project lists.
- **Do** show precheck issues as business-readable cards.
- **Do** pair every semantic color with text, not color alone.
- Preserve existing preview, confirmation and recovery steps for file and folder changes.
- **Do** keep API calls centralized in `frontend/src/api/client.ts`.

### Don't:

- Keep unavailable global destinations disabled. Existing project Matrix and Report workflows remain active.
- **Don't** use a landing-page hero for workflow screens.
- **Don't** create a toolbox page full of disconnected buttons.
- **Don't** show raw backend errors as final user guidance.
- **Don't** use gradient text, decorative glassmorphism, colored side-stripe cards, or identical icon-card grids.
- **Don't** require users to understand SQL, API paths, or backend state names.
- Keep enabled commands tied to real, supported operations.
