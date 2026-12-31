# ConnLab Frontend Guide

Status: current focused guidance for substantive React/UI work.

Read `PRODUCT.md`, `DESIGN.md`, and `DESIGN.json` only for changes to behavior, layout, interaction,
visual hierarchy, or product copy. Localized literals, defaults, mappings, and existing-state fixes
should stay local and use targeted tests.

## Dependency and responsibility

```text
pages -> features -> reusable components
pages/features -> typed API modules -> backend
```

- Route pages own route parameters, navigation, composition, and page-level loading/fatal errors.
- Feature modules own workflow components, selectors, hooks, field/table configuration, and local draft
  orchestration.
- Only frontend API modules call `fetch()`; components do not touch Office, SQLite, or local paths.
- Backend remains authoritative for persisted business decisions. Selectors derive display state from
  typed responses; they do not invent persistent truth.
- Prefer named business modules over universal form, panel, table, or workflow abstractions.

Do not reorganize folders merely to match an ideal tree. Extract when a page is accumulating multiple
change reasons, repeated decisions, or independently testable behavior.

## State and interaction

- Keep route/session state at the narrowest owner that must survive navigation.
- Use feature hooks for request orchestration and editable draft state.
- Use selectors for eligibility, disabled reasons, blockers, next actions, and display status.
- Avoid duplicating the same decision in JSX, hook state, and backend responses.
- Preserve loading, empty, error, read-only, cancellation, stale-response, and retry behavior relevant
  to the changed operation.
- Show server-derived registered paths where file operations require the operator to review source
  and destination. Do not expose unrelated internal paths; never treat a client path as authority.
  Relative destination input and explicit folder selection remain subject to backend validation.

### Project Workbench and Chapter 6

Keep [the Workbench](operational/ui3c_results_worksheet.md) a full-width overview. Use the current
Test Record projection for navigation and the group service for completion. Treat worksheet decisions,
per-step execution and Word verification separately. Keep evidence reads on demand. Do not restore
a permanent Step Actions column or introduce a second result editor. A return visit must validate the
complete step identity before restoring filters, focus and scroll. Measure visible focused steps and
editable group notes separately on the same isolated data.

For [plan changes and execution details](architecture/report_matrix_details.md), distinguish
Insert test step from Add execution detail beside the current row. Keep plan review local to the
selection and apply it once. Never extend a method change across groups implicitly. Keep ordinary
result entry inline. Preserve the operator's input on conflicts and offer recovery only when the
original scope and structure still match. Use detail identities for keys and derive labels from order.

## UI quality

- Optimize for a 14-inch Windows laptop and operator workflows: current state, blockers, and next
  actions should be obvious.
- Use restrained semantic color paired with text; avoid decorative hierarchy that competes with work.
- Reuse established components and styles when they fit. A helper skill is optional, not a gate.
- Keep mock/reference content clearly inactive and do not present unimplemented features as available.
- User-facing errors should be actionable and omit raw stack traces or backend identifiers unless the
  surface is explicitly diagnostic.

## Shared actions and incremental migration

Start with the operator's object, next action, blocking conditions and recovery path. Distinguish
navigation, reading, writing and removal. Keep availability, business callbacks, file authority
and confirmation in their existing owners. Follow [DESIGN.md](../DESIGN.md) and
[the control tokens](../DESIGN.json) for new work.

Use [Actions.tsx](../frontend/src/components/common/Actions.tsx) and
[UiIcon](../frontend/src/components/common/UiIcon.tsx). A page supplies labels and callbacks.

```tsx
<ActionBar label="Project list controls">
  <SearchField label="Search projects" value={query} onChange={e => setQuery(e.target.value)} />
  <ActionButton variant="primary" icon="library" onClick={openLibrary}>Open library</ActionButton>
  <IconButton icon="folder" label={openFolderLabel} onClick={openFolder} />
</ActionBar>
```

- The default button is secondary and has native `type="button"`. Give only the intended
  submitter `type="submit"`. Keep cancellation enabled during an active job when supported.
  Use `busy` for a pending action that must reject repeat clicks. Supply its current text.
- Choose compact row actions, standard toolbars or large standalone steps. Icon-only buttons
  need a label naming the target. Keep keyboard focus visible. Use `cl-select` on native
  filters. Preserve sort, disclosure, link, checkbox and form semantics.
- [Projects](../frontend/src/pages/ProjectListPage.tsx) demonstrates a top-bar group, live
  filtering and row actions. [Library](../frontend/src/pages/ReferenceLibraryPage.tsx) keeps
  draft entry separate from submitted search and reuses result panes while typing.
- Use [actions.css](../frontend/src/components/common/actions.css) for control styling.
  Keep layout in the route or feature. Update the matching tokens and examples together.
  Do not recolor legacy `primary-action` or `secondary-action` globally. Migrate one workflow
  at a time, check remaining callers before removing styles and retain an untouched comparison page.
- Keep slow work observable. Separate search, index scan, polling, file reads and receipt.
  Preserve cancellation, stale response checks, retry and partial results. Do not cache across
  projects, runtime instances or file versions without an invalidation strategy.

## Report editor handoff

- Use the [Phase 3 worksheet contract](operational/ui3c_results_worksheet.md) for step activation,
  return, save boundaries and acceptance. The 3C-1 worksheet is a read-only route.
  Keep the full report editor's live synchronization off that route. Measure visible
  target and verified source separately. Safe edit readiness applies from 3C-2.

- [ReportContentEditor](../frontend/src/features/report-workspace/ReportContentEditor.tsx)
  owns chapter navigation, accessible headings, comparison entry, unsaved guards and the footer.
  The active navigation item or narrow-screen picker displays the current chapter. Keep the
  editor heading visually hidden and focusable on return. Omit duplicate titles and dividers.
  Add a chapter editor inside this shell. Keep field rules, Word block identities, local
  selections and chapter validation inside the chapter. Keep the original save and discard
  contracts. Never infer overwrite or release permission from a button's color.
- Use a labeled `ActionBar` for a group. Use `ActionButton` with a leading `UiIcon` for
  import, reuse and save. Keep a trigger ref for focus after cancellation. Use compact
  `IconButton` with a target-specific label for repeated row actions. See the
  [equipment editor](../frontend/src/features/report-workspace/ReportEquipmentEditor.tsx).
  Use `SearchField` for filtering, as in
  [Purpose wording](../frontend/src/features/report-workspace/PurposeWordingLibrary.tsx).
  Search must not dirty a draft. Keep deliberate form submission and native file pickers.
- The [route rules](../frontend/src/features/report-workspace/reportWorkspaceControls.css)
  apply to controls and tables inside `.report-workspace-page`. Use a 12px region gap,
  8px action gap, 13px field labels, 14px inputs and 32px row controls. Preserve native
  dates, checkboxes and file input semantics. Use table headers with scope, stable row IDs
  and a named, keyboard-scrollable local overflow region for wide tables. Wrap full file
  names and let long text grow or scroll inside its field.
- For future sample dates or photo groups, compose labeled inputs and compact row commands.
  Keep grouping, numbering, image ownership and validation in the responsible editor.
  Extract a shared editor only when multiple chapters actually use the same behavior.
  Keep Tools and body portals outside page selectors. Mark the report-only portal explicitly.
- Reuse the project read by the route boundary for the same entry only. Re-read on return.
  Keep report sync, source revision, preferred title and explicit retries authoritative.
  Measure production builds on the same fixtures, reporting UI readiness, request counts,
  API times and document I/O separately. Recheck Tools after changing shared code.

## Validation

- Test behavior through the narrowest public seam that proves it.
- Run relevant frontend tests and `npm run build` for substantive TypeScript or build-affecting work.
- Use browser verification when observable interaction, layout, focus, navigation, or responsive
  behavior changed; do not require it for behavior already fully proven at a narrower seam.
- Review for requirement fit, stale async behavior, accessibility, narrow-width operation, direct
  `fetch()` leakage, and accidental business logic in display components.

### Acceptance for a migrated page

1. Capture the same isolated data before and after at 1366 × 768. Check shorter, narrow and wide
   windows, Windows scaling where available, long mixed-language names, paths and reachable paging.
   Record full rows visible and any inner scrolling. Compare an adjacent unmigrated route.
2. Check Tab, Enter, focus return, labels, disabled reasons, busy and duplicate clicks, loading,
   empty, error, cancel and retry where relevant. Verify no write bypasses existing confirmation.
   Run focused tests and then the affected project gate, e.g. `.\scripts\run_tests.ps1 -Suite Frontend`
   from the repository root. Run the tests and build sequentially.
3. Compare production builds on one machine with fixed data, viewport and cache conditions.
   Alternate builds, define readiness and record median, P75, slow samples and API counts.
   Separate route reloads, warm navigation, input response, selector time and file I/O.
   Aim for 20 or more samples per case. Recheck P75 regressions over 10% under equal conditions.
   Treat P75 of 100ms for input and 500ms for warm light-page navigation as trial targets.
4. Report measured scope and limitations, review ownership and rollback. Revert the page and
   its scoped styles together if needed. Retain shared controls used by other pages.
