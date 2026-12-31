# ConnLab Project Context

Status: current engineering context. Read the relevant section only; inspect code for exact behavior.

## Product and authority

ConnLab is an offline, Windows-first workbench for an electronic connector laboratory. Project is the
lifecycle and traceability container. Matrix is the authoritative map of what must be tested. Test
records, reports, fee evaluation, and approval packages are derived outputs.

The current foundation is Project Workbench / Matrix / Approval Package, moving toward Matrix-driven
laboratory execution. Do not revive the old `TestFlowManager` design or implement future execution
concepts merely because archived plans describe them.

Existing public-drive LTR workbooks and approved Word/Excel templates retain the authority assigned by
their implemented workflow. SQLite is a local cache, automation aid, and migration backup. Any
authority cutover must be an explicit task with migration and recovery behavior.

For Intake requests with a manually specified full DL, preview the public workbook before completion.
An exact existing number presents its current row beside the proposed replacement for confirmation.
An absent associated suffix (for example, `DL-2026-09-002A`) is eligible only when its base row exists;
show that base row read-only beside the proposed new row, then append the suffix as a separate row in
the base number's annual sheet. Revalidate the confirmed target/base state under the workbook write
transaction; a missing base, duplicate target, or stale row blocks the write. An associated append
never replaces the base row.

### Public project folders

Configure Public Project locations at the parent shared folder. The network layout uses
Open projects and Closed Projects beneath Lab Projects Folder, with the year from the full
registered LTR. The development layout uses Open and Closed.

Sync to Open requires an explicit selection for each replacement. It verifies the former public
contents in the project's local `History\Sync backups` before replacement, preserving the relative
file path in a dated operation folder. The project's History directory is excluded from public sync.

An existing Closed archive blocks another synchronization or approval move. A missing archive
can be restored only from the recorded local Backup Closed copy when its full file and directory
manifest matches the prior approval. An ambiguous, inaccessible or unverifiable archive requires
manual review. The existing Backup Closed command retains its local destination behavior.

## Request materials and independent planning

New Project now uses **Save materials**, not Create Temporary Project. The Settings
Temporary materials folder must be an existing ordinary directory. A preview lists
the original email/application and attachments and an editable email-derived folder
name. Saving exclusively creates that child folder and copies originals; it never
merges with an existing folder, clears Intake, applies an LTR, or creates a Project.
On copy failure, retained partial files are reported and never silently deleted.
Intake editing/autosave and the formal Apply LTR workflow remain unchanged.

Tools provides the shared Matrix editor with import/export, groups, steps, schedule,
points and method-version checking, and associated editable Fee Evaluation using the
same fee rules and workbook format. Matrix/Fee values live in the current browser
session; exports retain file copies. No hidden Project, Matrix authority, Fee authority,
or business database records are created. Matrix changes keep the prior fee estimate
and edits until explicit recalculation. Project-specific record/report publication
and lifecycle actions are not exposed by this independent workspace.

Project application forms and reports use [one-time import and explicit output](operational/rpt01.md).
An imported application original supplies the retained layout. Both output paths use confirmed project
facts. Report edits and reviews use the version in ConnLab, including retained layout and assets.
Project Word and PDF files are outputs. Only explicit import adopts another source. Approved templates,
LTR registration, Matrix, professional evidence, retest history and release authority remain separate.
External output checks belong to generation, delivery and submission.

Tools > Edit Report opens an existing Word report in the shared Chapter 0 editor and
downloads an edited copy. The standalone editor reads the document's header, including
its report number, and applies only supported first-page edits. Matching continuation
numbers follow the edit. The project editor displays the registered LTR read-only and
keeps its existing project save workflow. The original Word file and project registration
are never written by the standalone tool.

Legacy no-LTR projects remain stored, but are excluded from normal Projects catalogs.
Their former workspace URLs display a read-only recovery screen. Users can download
all retained Matrix/Fee edit data, or explicitly replace the Tools session with the
retained Matrix and safely matched pricing edits. Missing groups, steps and inactive
fees are reported as retained but not imported; an incomplete Matrix does not block
recovery-file download. Formal registration proceeds through normal Intake.

Historical `ProjectTemporaryContext.intake_snapshot_json`, conversion API and
`ltr_registration` journals are retained for data compatibility and interrupted
historical write recovery. They are not current creation/conversion UI. The old
journal still records the original project and frozen workbook intent; this change
neither rewrites nor removes those records, source material, or existing authority.

Validation uses isolated directories and SQLite stores. No real public workbook or
business project folder is changed by the tests.

## Domain ownership

- **Project** owns lifecycle identity and traceability.
- **Matrix** owns confirmed test intent, grouping, methods, conditions, samples, and execution mapping.
- **Application/Precheck** own intake facts and the first quality gate.
- **LTR and project-folder workflows** operate downstream of a confirmed Project.
- **Runtime projections and UI models** are derived views, not identity.
- **Test records, reports, fee drafts, and approval packages** consume confirmed authority; they do not
  redefine it.
- **Word/Excel/PDF/email files** are external inputs, outputs, or configured authorities, not a reason
  to store the domain as untyped strings.

When ownership is unclear, trace the current entry point, persisted record, write path, and consumers.
Do not use a dated snapshot as a substitute for the code.

### Project closure and registry location

- Workbench action panels are always displayed alongside/below the Matrix. The Hide Actions / Show
  Actions toggle and its collapse state have been removed; Step Actions, Folder Actions and the other
  existing side-column content keep their behavior. Matrix Editor also always displays its group-step
  workspace; its Hide/Show step details toggle and collapse state have been removed.
  Close project is at the far right of the Workbench top bar and retains its confirmation dialog;
  standalone layouts without a top bar retain their in-place action.
  LTR Information follows Folder Actions both before and after Matrix confirmation, including the
  default single-row draft preview. It uses the same Basic Information status and LTR update workflow;
  showing the card does not confirm a Matrix or change LTR update eligibility.

- The unified project library distinguishes managed file membership from business
  Project identity and lifecycle. Full LTR stays the business reference; titles,
  directory locations and ordinary file contents may change independently.
  Project-level portable snapshots must retain the declared relational/JSON data
  and required external assets, rather than only a directory identity manifest.
  Receiving a separate copy does not silently switch the active working folder or
  transfer public-drive write permission. See
  [project library architecture](architecture/project_library.md) and its current
  task acceptance status before treating portability as verified.

- Historical folders registered through Tools are separate `legacy_project_records`, browsed through
  Projects > Legacy. They retain original paths/structures and do not create business Projects, LTR or
  Matrix authority. Numbers and legacy IDs are identity hints only; explicit Keep Separate never
  merges or overwrites business data. Reconnecting a moved folder updates only the registration link.

- Business lifecycle and registry location are independent. A closed project is still a normal
  record; a project in the recycle bin (`trash`) or retained history (`history`) keeps its lifecycle.
- The immutable internal `project_id` identifies the retained aggregate. A displayed DL number does
  not identify a unique database record and must never be used as a replacement or deletion key.
- Registry moves retain Matrix, fee and output records, LTR associations and ownership, and external
  files. Conflict-aware restore can move the current records into history; it never overwrites them.
- Normal lists, selectors, counts and work queues exclude hidden records. Read-only inspection and
  audit can still resolve them; ordinary writes require restoration first.
- Registry transitions and business writes share the project-generation lock. A queued or running
  generation prevents a registry move; transitions revalidate all conflicts in one transaction.
- Workbench closure defaults its reason dropdown to Completed and offers Cancelled, Unable to
  continue and Other. There is no Select a reason placeholder. Confirming sends the selected reason;
  reopening the dialog resets it to Completed. Add note reveals an optional field for every category.
  The dialog shows only its controls and actions; title, project reference and reason label remain
  available to assistive technology, and the retention explanation is omitted.
  The lifecycle API accepts an empty note for every category. Output
  status checks stay outside the confirmation and do not block closure. Reopening is separate from
  restoring a hidden record.
- [Management behavior and acceptance](project_registry_management.md) defines this boundary.

- Closed or stopped Workbench projects show one compact Reopen project action in the same bottom
  position as Close project. It restores editing immediately without a reason form or a second
  confirmation. The lifecycle card headings, explanatory text and repeated read-only note are omitted;
  the page's read-only context remains. Only failures appear below the action, and it is disabled
  while running. The backend records `Reopened by operator.` when no reason is supplied, preserving
  explicit reasons from existing API callers. Audit events retain time, previous closure metadata
  and the configured local operator display name (a display setting, not authentication). Restoration
  uses the saved prior business state; missing history still blocks it. Existing Matrix, fee, report
  and external file records are retained, and public folders are not moved. Navigating to another
  project suppresses late reopening responses.

### Matrix draft lifecycle

- A Project has at most one editable Matrix working draft (`status = draft`).
- Imported working drafts can autosave before the first confirmation. Saving does not establish
  confirmed authority; first confirmation reuses the imported draft and preserves source lineage.
- Registry Matrix confirmation is derived from active confirmed authority, not legacy Project status;
  it does not imply that all prerequisites for test execution are satisfied.
- First confirmation retains source lineage. On the current-copy path a subsequent plan edit
  updates the same current Matrix and advances its revision. Legacy confirmed snapshots remain
  readable under the compatibility rules.
- Startup reconciliation may physically remove only stale draft aggregates that are not referenced by
  any confirmed Matrix version. Source-import snapshots and confirmed Matrix history remain intact.
- Archived drafts are read-only and cannot be reactivated by a stale save request.
- Step numbers are numeric. Suffixes such as (a) label footnotes. Existing physical references retain
  their original spelling. Editing a marker on an unambiguous number preserves the step's content.
  Saving a draft leaves the active plan unchanged. Apply in Report Editor uses the same Matrix
  confirmation transaction. Execution detail numbers such as 3-2 exist only in output projections
  and the worksheet. See the
  [current Matrix migration baseline](architecture/current_matrix_baseline.md) for the compatibility
  boundary and the P3 exit checks.
- An excluded group keeps its text in the working draft. Null inherits defaults; an explicit empty
  string clears that step's text. Description does not change the canonical test-item classification.
- Manual Matrix drafts can autosave without importing a file; first save establishes reusable manual
  source lineage. Original methods are preserved when no external Standard catalog is available.
- If Confirm finds that its saved editor draft is missing, the editor preserves local inputs and
  checks the latest session. Only an unchanged confirmed Matrix with no available working draft can
  recover: save the captured inputs again and retry confirmation once with the returned draft tokens.
  A changed authority, another available draft, or edits made during recovery stop confirmation;
  connection failures leave the inputs available for retry. The editor never automatically rebases
  and confirms old inputs onto a newer authority or reactivates an archived draft.

## Architecture seams

### Standalone Tools layout

- Tools presents one compact action area, in workflow order: equipment update, mechanical summary,
  temperature rise, customer report, then encryption. Action groups keep their existing feature state without separate card surfaces. `ToolsFeedback` only places feature
  feedback in the page's shared region below all actions, keeping visual and keyboard order aligned;
  it owns no business data. Standalone feature rendering keeps feedback inline.
- Mechanical Summary opens a multiple-file picker; selecting files reveals the existing review and
  confirmation workflow below the actions. Cancelling selection preserves the current review.
  Input reset allows selecting the same sources again. Original files and output rules are unchanged.
- Generate Customer Report verifies the selected Internal Report before starting Word. On this
  computer, Tools uses the Windows file picker and saves the customer copy beside the selected
  internal document. The review shows Chapter 3 descriptions and part numbers in Word order,
  selected by default. Unchecked rows are omitted from the customer copy. When the target already
  exists, the operator can overwrite without a backup or keep the previous copy in
  History/Customer Reports and replace it. Both actions require the destination to match the reviewed
  version. After saving, Tools shows the full path as an action that opens the new report in Word.
  Tools accessed from another computer uses the browser download.
  Standalone Tools conversion retains the authored per-sample maximum and average temperature-rise
  summary rows. It copies the original chart and its plotted values, detaching the source Excel
  workbook from that chart. For protected Tools uploads, the reviewed readable package can be
  retained in memory for that selection for up to five minutes. Preparing the output rechecks the
  original upload fingerprint and releases the snapshot; cancellation also releases it. ConnLab
  can prepare directly from the original upload when the snapshot is unavailable. Report Workspace
  retains its review of managed measurement results.

### Standalone Tools folder encryption

- The encryption split button opens the most recent accepted source mode directly, starting with
  `Encrypt one file…`. The main button uses the selected menu action as its label. Its arrow opens
  two actions beside it. A completed non-cancelled request remembers
  the mode for the current browser and data instance. The two modes open the Windows Common Item
  Dialog. File selection saves only the selected file. Folder selection processes only direct files,
  excluding subfolders. Both process `.doc`,
  `.docx`, `.xls`, `.xlsx`, `.ppt`, `.pptx` without file uploads or browser downloads.
  Each verified `_Secured` copy is saved beside its
  source; existing names receive ` (1)`, ` (2)`, etc. Original and previous output files are never
  replaced. Existing `_Secured` copies, Office temporary files, unsupported files and reparse links
  are skipped. Single-file mode supports the same six formats. Word and PowerPoint use `DGLAB`;
  Excel requires a filename starting with a valid LTR and uses the derived `YYYYMMNNN` plus suffix.
  In native folder mode, Excel files without a valid leading LTR are skipped before staging;
  only eligible files whose encryption/save operation fails count as failed. Single-file mode
  still rejects an invalid Excel filename with a clear error.
- PowerPoint output explicitly preserves binary `.ppt` or OOXML `.pptx`. Binary verification checks
  the CurrentUserAtom encrypted header token defined by [MS-PPT] 2.3.2; OOXML verification checks the
  encrypted package streams. Both reuse the existing owned PowerPoint lifecycle.
- `/api/tools/encrypt-local-file` and `/api/tools/encrypt-local-folder` accept no client-supplied paths. They require a same-origin
  loopback request with an explicit application header, then obtain the path from the native picker.
  Folder traversal, source-change checks, owned sibling staging and atomic no-replace publication live
  in `ToolsLocalFolderGateway`; application policy reuses `ToolsService.encrypt_copy`. Windows uses
  no-replace rename, including volumes without hard-link support. Excel's existing DL password rule
  remains unchanged. No project registry/History records are written.
- Folder results show compact counts and the selected path on the page. A failure does not discard other
  successful copies. There is no confirmation/upload stage; cancelling the picker writes nothing.
  Up to 500 eligible source documents are accepted per operation; existing secured copies do not
  consume this limit. A scan failure stops before writes. Source and folder identities are rechecked
  before publication, and owned staging is removed after success or failure. Office only opens a
  local working copy inside this staging directory, so legacy metadata saves cannot alter originals.
- Single-file mode displays the saved filename and parent directory. It does not enumerate neighbors;
  cancellation preserves prior feedback, and invalid files or unnumbered Excel produce a clear error
  without writing a copy. The original `/api/tools/encrypt-copy` upload/download API remains compatible
  but is no longer used by the Tools encryption UI.
- The prior `/api/tools/encrypt-folder` upload endpoint remains compatible but is no longer used by
  the folder UI. It validates one relative-path tree, Windows/Unicode duplicate names,
  encrypted-file/directory conflicts and upload bounds before encryption. Limits are 500 files,
  100 MiB per file and 500 MiB total. Per-file failures do not discard successful copies; failed or
  skipped plaintext inputs never enter the result archive.
- The ZIP preserves relative folder paths and `_Secured` names. Its UTF-8 `EncryptionSummary.csv`
  records every submitted outcome without passwords and escapes spreadsheet formulas. An all-failed
  batch returns only this report with an explicit zero-success warning. Browser downloads retain
  ordinary duplicate-name handling; staging is request-owned and cleaned after download/failure.
- Acceptance covers nested and Unicode names, unchanged source bytes, existing password derivation,
  partial/all failure, invalid paths and size limits, cancellation/retry, duplicate submissions and
  suppressed late downloads after leaving Tools. Real Office/browser checks use disposable fixtures.

### Standalone Tools temperature curves

- `Tools > Generate Temperature-Rise Curves` opens `/tools/temperature-rise`. It reads scanner
  `.xls/.xlsx/.xlsm/.csv` values without VBA, requires human confirmation of column roles, ordered sample
  channels and row exclusions, and writes only an independent download. Original source files and
  all project/report authorities remain untouched.
- `temperature_rise` owns the pure stable-stage/statistics/fit/current/Derating calculations;
  `temperature_data_preparation` validates operator selections and flags suspicious readings.
  `ToolsTemperatureService` coordinates a workbook port; `TemperatureWorkbookGateway` owns bounded
  Excel IO and native charts. The UI keeps one editable session and invalidates dependent results
  after input changes; late responses cannot revive discarded state.
- See `docs/temperature_rise_tool.md` for numerical baselines, scope, limitations and acceptance.

### Standalone Tools equipment update

- Tools includes `Update Equipment List` beside the existing customer-report conversion and encrypted
  copy tools. It accepts a compatible Internal Report `.docx` plus either an uploaded equipment
  selection `.docx` or pasted equipment IDs. Calibration data comes from the active Settings workbook.
- The standalone service shares the project report's ordered matching, ID normalization, first-match,
  incomplete-field, L-series calibration marker, and expired-date rules. It writes a new
  `_EquipmentUpdated.docx` download using the existing protected Word adapter; the original report,
  equipment selection, project registry, current-report authority and History are not changed.
- The read-only XLSX tabular adapter decodes numeric calendar cells from built-in/custom number
  formats and the workbook's 1900/1904 date system into ISO dates, retaining fractional times.
  Text dates, `N/A`, `Not calibrated`, ordinary numbers, pure times and elapsed durations retain
  their original values; column names and number magnitude never imply dates. Formula cells use
  cached values only. Missing styles and unresolved locale-dependent implied formats retain raw
  values; unambiguous implied calendar IDs are supported, and explicit format codes take precedence.
  The LTR-number snapshot scan is unchanged.
- Success is shown beside the tool as concise green download feedback. Only actual unmatched,
  incomplete or expired references need review. Feedback is transported with the download in a bounded
  header; unusually large issue lists show retained IDs and an explicit remaining count, not silent
  truncation. Inputs and calibration bytes are checked for changes while preparing the output.
- Equipment updates are restricted to one current Section 7 EQUIPMENTS table. Heading recognition
  tolerates whitespace, tabs, common separators, case and full-width characters. The five visible
  fields are read once per actual Word cell, including horizontal spans; tables in other chapters
  are never a fallback. Missing or ambiguous targets stop with actionable guidance.
- Current inserted/moved-in heading and table content is recognised, while deleted/moved-out content
  is excluded. Only the target table's revisions are resolved before rebuilding: all old data rows
  are removed, and new rows contain only the ordered unique equipment IDs and catalog values.
  Reusable cell/row formatting and horizontal spans are retained where safe; unusable old rows do
  not block rebuilding from the valid header. Other chapters' XML, revision history, review-display
  settings and document password protection remain unchanged. No document-wide revision acceptance
  or synthetic tracking of the generated equipment rows is performed.
- Refilled equipment text retains the cell's paragraph-mark typography when Word has removed the
  old text runs. Existing direct run formatting takes precedence; updates do not select a fixed font
  or fall back to the document default merely because an operator cleared the cell contents.
- Unsupported/unreadable documents or unavailable calibration data stop the download with guidance;
  only the request-owned temporary uploads/output are cleaned. Leaving Tools suppresses late downloads.
  Acceptance covers both selection modes, content preservation, original-file protection, failure
  cleanup, catalog changes, duplicate requests, and the existing two Tools workflows.

### Basic Information confirmation

- Normal Basic Information entry reads the latest confirmed values; before first confirmation it
  preserves the initialized/saved draft. Merely entering never deletes or rewrites another draft.
- A successful autosave marks only the current browser history entry for draft recovery on refresh.
  Cancel and fresh entry load confirmed authority again; previously saved draft records remain intact.
- Confirm is disabled when normalized fields equal current authority and source/sample information
  has not changed. Editing and then reverting does not create a revision; equivalent supported date
  formats and empty whitespace are not material changes. First confirmation and source/sample review
  remain available after normal validation. Repeated identical backend confirmation preserves the
  record identity/version; changed fields or source/sample authority create a new immutable version.

### Windows file and folder opens

- User-initiated local file and directory opens use the shared Windows Shell launcher. Explorer finds
  the verified folder path, and associated applications use evidence from the Shell launch and their
  windows. Opening a containing folder resolves to the verified parent directory.
- Restore and foreground only an identified target window. The existing open result stands if
  Windows declines activation or the target cannot be identified. The shared code restores minimized
  windows and verifies the resulting foreground handle without forcing a window size.
- Basic Information keeps its isolated read-only Excel session and exact LTR cell navigation.
  Once navigation succeeds, foreground the HWND of that Excel session. Browser downloads and
  Office background processing retain their existing behavior.

### Test steps and report evidence

For ordinary current reports see [Matrix and Report Editor](architecture/report_matrix_details.md).
Chapters 4 and 5 summarize the plan. Chapter 6 can expand one step into several executions.
Count the parent once, and keep condition-dependent evidence with its original execution scope.

[Step semantics and report safety](operational/ui3a_step_semantics.md) covers the three workspaces,
state ownership, Matrix revision handling and legacy evidence. Follow the approved
[Phase 3 roadmap](operational/ui3c_results_worksheet.md). The 3C-1 read-only Chapter 6
route is separate from the live editor. Step Actions remains during the transition
through 3C-2. The full-width overview in 3C-3 removes it while preserving folder,
LTR and group completion actions.
A later LLCR reading can still be absolute. Mis-mating is independent
of insertion and withdrawal force. New report result and verdict fields start empty in storage.
The current Chapter 6 editor shows italic suggestions until Done acknowledges the row.
See [current progress and result entry](operational/ux02.md) for the completion rules.

### Report Workspace presentation

- New projects and projects that have adopted independent report content save report edits within
  ConnLab. Word is generated on request against the current approved template. Project output
  edits are isolated from the internal draft. Explicit import and publication preserve approved
  source and release records. See [Word output and migration](operational/word_one_way_output.md).
  [Live report ownership and recovery](architecture/ConnLab_Live_Report.md) describes the earlier
  connected-file model where it is still needed for migration or historical recovery.
- [Purpose and Conclusions](operational/report_chapter_wording.md) use one text editor per
  chapter. Save as template works on a copy of the current unsaved text. It preserves the report
  draft. Publication uses the prepared Word file, including only results actually applied to
  that branch. Confirm Chapter 2 separately for the selected scope.
- Chapter 3 starts from the confirmed sample rows and receipt date. Normal receipt edits and
  figure numbering target recognized wording only. Keep manual text in Report wording and
  record inspection findings only when confirmed. Sample comparisons apply selected changes
  to the report only. Keep Description and Part # for matching. Hidden values belong to the
  internal revision history, outside the visible Word table and customer document.
- The sample gallery keeps links by sample row and Word photo identity. Preserve annotated
  Word groups in place. Resolve unsafe reference or layout changes in Word. Preview Word
  renders a temporary copy including the current chapter edits and seeks the chapter page.
  Verify reopened Word content, repeated table headers, figure/caption pagination and the
  prior revision on isolated projects before delivering structural changes.
- Convert to customer report opens one review for the current saved internal Word. Chapter 3
  sample rows are shown in Word order and start selected. Reopening uses the choices saved for
  the same internal revision. On first save, the customer filename adds -CR to the internal
  report DL number and retains its full title and revision. An existing customer report keeps its
  filename and offers Cancel, Overwrite without backup, and Keep old copy and replace.
  Both replacements require the exact reviewed file. Only Keep old copy and replace writes a History
  copy. A changed destination requires a fresh confirmation and retains the current sample selections.
- Successful customer conversion stays on the selected report chapter. The header places the
  customer report below the internal report with a Word button on each row. Check customer report
  in the footer runs disclosure and delivery checks for the exact report pair and opens the results
  in a dialog over the current chapter.
  Explicit release review collects human confirmations and records delivery.
- Review binds the exact saved internal and customer pair to content, disclosure, coverage and
  page checks. Public submission rechecks the pair. Earlier partial deliveries still use the
  original receipt and must be resolved before editing. Historical acceptance below describes
  the previous delivery implementation.
- Earlier isolated native Word acceptance covered all six Internal and three Customer
  pages, real Windows file-lock partial save, same-database process restart and same-operation resume.
  This does not qualify a release package or second computer. That acceptance case bound existing
  appendix targets through the public API; this was not evidence that basic UI controls were absent.
  Batch preparation now defaults to explicit appendix selection when existing appendices are found,
  distinguishes replacement from addition in preview, and reopens saved result locations for editing.
  Restored locations match exact current coordinates, not candidate list order; missing candidates
  never silently become a new appendix. Editing invalidates confirmation until another preview.
  Automatic location coordinates may be null in saved API requests and are handled as automatic,
  not as an unavailable explicit row. See `docs/operational/report_existing_targets_20261108.md` and
  the earlier delivery acceptance record for their respective evidence and bounds.

- Update report content includes source-bound semantic region review, confirmed batch photo mappings,
  figure-number changes and Word/PDF visual previews. Submission is separate.
  Imported layout content retains unresolved inherited facts until current scoped
  evidence is confirmed; a matching date or result tag alone does not approve other old results/Pass.
- Photo proposals are hints, not authority. Step photos bind Matrix Group/Step; sample-overview and
  project-context photos do not invent steps. Photo bytes, target slots and Matrix identity invalidate
  stale mappings. Numbering changes only exact numeric spans; ambiguous floating order, fields or
  compound-number assignments require review instead of guessed rewrites.
- Word preview uses an owned automation process with macros/linked updates disabled and a read-only
  retained copy. PDF assets bind the exact output SHA and are reused for download. Located changed
  anchors guide page inspection; full-document visual confirmation remains separate from content
  completeness and formal release. Microsoft Word/pywin32 are required on the rendering host.

- Retained evidence supports qualitative Tools matrices, explicit IR/DWV cell selections and
  multi-stage direct resistance/ΔR records in the existing report batch chain. Stage and quantity,
  source observations and project acceptance are separate. Missing data never supplies Pass.
- Related reports require scoped source/version/location and applicability decisions. Selected DOCX
  temperature regions retain only their safe relationship closure; complete externally linked chart
  caches may be explicitly frozen without opening their workbook. For customer copies, explicitly
  authorized linked temperature evidence contributes the measured maxima and its reviewed source
  attribution. Reference exemptions are bound to the exact retained visible text. Date fact
  updates can bind an exact paragraph fingerprint rather than replacing identical text globally.

- Report Workspace shares the global page title/action bar, showing the registered LTR and latest
  confirmed Basic Information description/test item with existing Project fallbacks; unconfirmed
  drafts never supply that label. Optional label lookups do not block report operations.
- Authority version counters are not displayed in a permanent strip. Existing contextual blockers
  still explain missing confirmation or mismatched sources; authority checks remain unchanged.
- Report Workspace opens the connected Word on the selected section. Daily navigation uses
  a sidebar on wide screens and a selector on narrow screens. Confirming LLCR readings and
  writing them to Word remain separate. File actions include history, backup and export.
  - [Notes in Sections 3–7](operational/report_b3b.md) use the report draft and the same save
    plan as Preview. Treat symbols as text. Only an explicit association creates a new linked
    table note. Keep customer disclosure review separate from writing the internal report.
  - Section 7 exposes a report-local equipment list. A new empty report may start with IDs from the
    project's `EquipmentID.docx`. Importing an equipment file or initializing from a historical
    report uses the valid IDs in source order, skipping duplicates. A changed nonempty list is
    replaced only after confirmation. Cancellation, failed reads and sources without valid IDs
    preserve the current selection. Pasting appends rows. The full editor flags duplicates instead of
    silently removing them. `Check equipment` reviews the current ordered list, including unsaved
    edits and the current first-page Dates Tested draft. Explicit Check fills new or changed
    ID-only rows in the draft when the catalog returns a unique, complete, applicable match without
    warnings. Initial loading never fills rows. For unchanged IDs keep the original, enter manual details or explicitly
    adopt a complete matching row. Preview and Save use those same effective rows. Calibration is
    evaluated over Dates Tested, separately from expiry today. See
    [the Chapter 7 contract](operational/report_b3b.md).
    For DG-L/L-series equipment, the catalog's `Not calibrated` marker
    is preserved in Last Cal. and does not count as missing calibration information; it is not a valid
    date/marker for Q-series equipment or Cal. Due. Actual missing names/manufacturers/dates and
    invalid due dates still need attention. The unified save reports completion inline. Problem
    cells expose review guidance on hover, focus, and click.
    Equipment catalog reads prefer the existing offline `.xls` reader, falling back to read-only Excel
    only when it cannot open the workbook; date normalization, row order, limits, and stable hash checks
    remain unchanged. No duplicate-source warning or extra equipment authority revision is introduced.
    The compatibility equipment action for reports without a recognized chapter retains the missing
    selection dialog and its project file rules. A validated complete
    `EquipmentID.docx` is published without replacing an existing path, under the same project writer
    slot; redirected/missing parents and competing file creation fail closed. The saved selection is
    retained if the report update later fails, so the next one-click retry reads it directly. Existing
    but unreadable selections do not offer an overwrite/import fallback. Inputs never authorize an
    arbitrary server path. Source/catalog stable hashes and configured identities are rechecked after
    staging (including no-op) and before publication. Changed report revisions retain `History/Report`;
    unchanged content and due-date colors do not create an archive. Legacy preview/update APIs remain
    compatible, but the UI no longer exposes external-row corrections or expired-calibration consent.
- Entry resolves existing reports first. In an empty registered folder the approved template
  opens directly in the chapter editor. The preparation marker distinguishes unpublished
  chapters from legacy outputs. Preview and chapter changes leave the official folder empty.
  Create installs the reviewed bytes once. Import can apply selected differences or explicitly
  replace a report with recovery history. Historical Purpose remains available in chapter 1.
  Customer generation and submission checks require the actual project file for report work.
- The header provides `Open project folder` immediately left of `Back to Workspace`, independently
  of report existence. Only local official-folder availability enables it; loading, missing,
  unavailable or failed checks explain the disabled state on hover. Public-drive blockers do not
  gate this action. It uses the existing project-ID-resolved backend opener, never the displayed
  report path as input. Old retained outputs remain available for explicit migration.

### Project Schedule in Matrix Editor

- Project Schedule fields are edited in Matrix Editor and confirmed through its single `Confirm Matrix`
  action. Post-test buffer, planned start, test completion and estimated completion are Matrix draft
  fields: changing only these fields still creates a new confirmed Matrix version. Confirm Matrix
  validates the three required ISO dates, their order and the buffer before publication. Calculated
  Matrix days can suggest dates; the sample-received date remains Basic Information authority.
- Independently confirmed Project Schedule revisions from older releases remain readable as migration
  evidence, but no new independent revision is created. When a historical confirmed revision differs
  from Matrix dates, the editor prefills its actual confirmed dates into empty Matrix draft date fields;
  nonempty saved draft fields and an intentionally blank zero-day buffer remain untouched. The older
  values are shown for review before the operator uses `Confirm Matrix`. Publication checks the
  historical revision and supersedes it atomically. Until then, formal outputs are blocked instead of
  silently using older Matrix dates or deleting newer historical work.
- Formal outputs read planned dates and buffer from the confirmed Matrix, and sample receipt from Basic
  Information. A missing Basic sample-received date remains an output-level blocker, not a Matrix
  confirmation blocker. Incomplete confirmed Matrix history remains readable but cannot produce
  date-dependent outputs. The retired Project Schedule write API cannot publish a second date authority.
- Loading a saved Matrix draft preserves its rows, order and cleared text; a source preview may supply
  review metadata and excluded-group context, never reinsert deleted test rows. Existing schedule
  tables and external project outputs are not replaced to deploy this change.

### Test points in Matrix Editor

- LLCR/CR project point IDs are shared by all Matrix steps and edited in the Matrix Editor draft.
  They become authority only through `Confirm Matrix`, together with the rest of the Matrix. New
  Group/step point subsets are no longer supported. Existing confirmed versions retain their saved
  subsets for historical reading and projections; an old draft with subsets must be explicitly
  switched to project-wide points before another Matrix confirmation, never cleared on load.
- Older independently confirmed point profiles remain readable as migration evidence. Only explicit
  IDs with a matching count may prefill the Matrix editor for review; count-only suggestions must not
  become authoritative point IDs. The retired independent Setup confirmation cannot publish a second
  authority. Fee and LLCR/CR record projections prefer the confirmed Matrix point plan; older
  projects without one can still read their existing point-profile authority for compatibility.
  That read-only fallback does not guess IDs or publish a new independent point authority.
- A workbook downloaded from an unconfirmed Matrix editor is a draft preview, not a formal test record.
  IR and DWV share optional measurement-pair text in the same Matrix draft (`electrical_point_pairs`).
  One compact text box sits beside `IR / DWV test points`, without a separate count label, categories,
  Group/step settings or coverage lists. Commas, Chinese commas, semicolons, Chinese semicolons,
  ideographic commas and line breaks separate pairs; empty entries are ignored. Pair operators such
  as `&`, `and` and `-` belong to the label, never split endpoints. For example,
  `Odd&Even，P1&P2, P1 and S2；PE-HOUSING` is four readings per sample. Text is retained for reopening;
  the backend derives the count (at most 8192 pairs and 65536 characters) rather than trusting a
  client-supplied count. Blank text clears electrical points; separator-only text is invalid.
  Existing separate numeric JSON fields remain readable for compatibility, with no label guessing or
  writes on load. Numeric-only editor input retains legacy count behavior. Unequal legacy counts
  require an explicit shared value before another editor confirmation. New pair text takes precedence
  over legacy counts, including an explicit clear. Each pair means one reading, not two connector
  pins or a sample number.
  The shared count applies to all selected IR/DWV steps, becomes authority only with `Confirm Matrix`,
  and populates the existing confirmed Step quantity snapshot. Fee consumes samples × points (the first quantity in `5+5(d)`),
  never live Matrix draft values. Clearing a previously confirmed electrical count restores quantity
  review; newly added steps inherit the configured count, removed/unselected steps do not contribute.
  LLCR/CR IDs and their compatibility fingerprints remain independent of these electrical counts.
  Historical JSON profiles without electrical settings remain readable without migration.
  Measurement pairs are entered and reviewed manually in Matrix Editor, then become authority through
  `Confirm Matrix`. Automatic extraction from specifications is not part of the required workflow.
- IR/DWV blank-record workbook generation is implemented through `IR&DWV Form` in Matrix Editor,
  using the IR/DWV Excel template discovered in the active managed Template folder and Matrix groups, sample quantities, measurement pairs,
  conditions and requirements. IR and DWV share each round's form; measured results remain blank.
  The writer uses `openpyxl`, not Excel COM.
- Matrix Editor and Workbench resolve Test Record (FDQF-E-036) and IR/DWV (FDQF-E-033)
  from the active managed Template folder. Fee and Customer Feedback also use the managed folder.
  Application Form uses the verified request Word file for this project. LLCR, CR and Test Status
  build their workbooks from Matrix data without a separate Office template.
- LLCR/CR and IR/DWV form actions in Matrix Editor first check whether the current on-screen Matrix
  matches the confirmed authority. Unconfirmed edits stay in a browser-downloaded preview; a verified confirmed
  Matrix may publish into its `Test results` folder. A same-name formal form requires explicit approval
  to preserve the old file under local `History/Test results` before saving a new blank form. No
  measured form is silently overwritten, and changed files or interrupted publication fail closed.
  IR/DWV files use the registered LTR plus `IR&DWV Record.xlsx`; unconfirmed downloads add
  the ` draft` suffix. A confirmed Matrix without an available official folder downloads the
  confirmed name, while internal download artifacts retain unique task-owned paths.
- If a CR fee row combines steps with different selected point counts, Matrix confirmation remains
  available, but that fee line requires human review rather than pricing from only the first step.
- On first formal LTR registration from New Project, Workbench prepares the local project directory
  once from the saved registration. Existing linked projects keep their directories. Workbench
  exposes controls when preparation needs review, retry, or recovery, and keeps Generate files
  separate. The basic folder operation creates/reuses a registered-LTR project directory and
  archives available request materials. It requires an editable project and an existing writable
  save root, but no confirmed Matrix/Fee/Basic Information or Office template. A linked directory is
  retained even if its description changes. Missing structural subfolders may be added; manual files
  are never replaced. Unknown same-name directories require explicit ownership confirmation. Manifest
  and SQLite association commit before optional material copies. Individual unavailable sources or
  copy conflicts become issues while the directory remains usable/openable/syncable.
  Basic creation has its own recoverable journal, sharing the existing canonical project writer lock;
  unfinished basic, legacy generation and report delivery operations cannot bypass one another.
  See `docs/operational/project_folder_basic_phase1_20261109.md` for migration and recovery boundaries.
- Public workflow retains a versioned, explicitly confirmed root/year/full-LTR/directory identity
  association before copying any files. Description changes preserve the actual associated path;
  there is no automatic public rename. Missing/invalid associations require immediate-child exact
  full-LTR candidate review, including unique candidates; base and suffix numbers stay distinct.
  Inaccessible enumeration blocks selection. Ordinary upload requires only the existing Open/year
  parents, and Submit requires existing Closed/year parents. Imported bindings are provenance until
  reconfirmed. Submit commits a move intent first; a restarted confirmation may finish metadata only
  when the exact Closed directory identity proves the same move.
  Workbench **同步到公共目录** previews the first association, then copies files to the working directory
  for the project year. A configured public root named `Lab Projects Folder` uses `Open projects/<year>`
  for working copies and `Closed Projects/<year>` for approved packages. The name is matched without
  regard to case on both the configured path and its resolved location, including a mapped drive or
  UNC share root. Other public roots use `Open/<year>` and `Closed/<year>`. A missing year directory
  is reported at the expected path even when the alternate layout exists. An earlier working-folder
  association in the alternate layout requires explicit review before syncing. Approval submission
  moves the confirmed package to its approved directory. Subsequent manual syncs copy new files.
  A local-only edit to a previously copied file requires
  explicit approval to archive its public version under `Sync backups` before updating it. A public edit,
  a missing previously copied file, or a differing file with no prior sync record needs manual review.
  Other eligible files can still be copied. The result lists conflicting paths and backup locations.
- The retained legacy Project Folder generation operation generates LLCR/CR workbooks and one combined
  `<registered LTR> IR&DWV Record.xlsx` in the official `Test results` folder for corresponding
  confirmed Matrix steps. LLCR/CR require explicit point IDs; IR/DWV require explicit measurement
  pairs and use the same configured template, sample quantities, rounds, conditions and requirements
  as Matrix Editor. Planned inputs remain blank without applicable confirmed measurements. Missing point coverage or measurement pairs alone
  skips the corresponding optional form with a reported issue. Missing templates, unusable individual
  projections and failures while preparing a new source artifact no longer block unrelated files.
  Required Forms validates the selected file's own authority dependencies: missing Fee blocks Fee Form,
  not Test Record, Test Status or Customer Feedback. Available request materials are retained even
  when another attachment or the selected Application Form source is missing. This opt-in is limited
  to recoverable Project Folder generation; direct material collection keeps its strict prerequisite.
  Ambiguous material sources and changed targets are not silently selected or overwritten.
  Each completed attempt persists an `issues` list and a partial
  outcome. Existing legacy recovery retains the files that need manual completion or a later explicit
  compatibility attempt. An ordinary successful attempt remains quiet. Projects without electrical steps do not
  require an IR/DWV template. Project identity, lifecycle, directory/path safety, changed inputs,
  final-file publication, registration recovery and unfinished cleanup still stop the operation;
  they are never treated as a harmless failed source artifact. Retained legacy rebuild APIs retain the
  existing explicit Backup and Rebuild review and History protections; partial completion does not
  grant overwrite or deletion authority. Old journals without outcome/issue fields remain readable.
  The retained in-place update API binds an existing target's hash and filesystem identity. In that
  explicitly approved compatibility flow, an unchanged same-name file is moved without replacement to the local
  `History/Test results` before the new blank form is published without overwriting. Interrupted
  moves and output registration are journaled and fail closed if an operator changes either file.
  Whole-folder Backup and Rebuild instead retains the former business folder under `History/Folders`.
  Workbench and rebuild review omit informational generated-file lists. Generation failures retain
  actionable error guidance; preflight and explicit archive/rebuild confirmation remain enforced.
- **Ordinary Test Record and Fee Form outputs** are managed by the engineer. Create Files, Matrix,
  and Required Forms use current confirmed business facts and the active templates. Test Record uses
  the registered LTR, Basic Information, and confirmed Matrix. LLCR/CR and IR/DWV also require their
  applicable points or measurement pairs. Fee Form requires current Confirmed Fee. Each missing input
  limits its own output. Moving, renaming, changing, or deleting an ordinary output does not remove
  confirmed data or require a replacement registration. Legacy output records remain available as
  history. Explicit output operations check the actual target and guard same-name files before any
  approved replacement. Unfinished publications retain bounded recovery evidence.
- **Test Record.docx** is a printable form. Populate the project, group, steps, conditions and
  specimens from the confirmed plan. Leave actual observations, results and signatures for the
  engineer. **LLCR Record.xlsx** and **CR Record.xlsx** are measurement input workbooks. They carry
  the planned groups, steps, specimens, points, conditions and calculation formulas. Engineers
  enter measured values and bulk corrections in Excel. CR displays the specified current separately
  and uses the independently entered actual current in its resistance formulas. Each stage can have
  its own CR setup when a worksheet covers multiple test stages.
- **LLCR and CR actual results** are retained after explicit workbook import and engineering
  confirmation in Results Worksheet. The review binds the active Matrix, group, full step token,
  specimens, points, readings, units, criteria, retained source checksum and original cells. CR
  review checks recorded voltage, bulk correction and actual current against the Matrix condition.
  Retests retain earlier signed reviews and must use eligible measurements for the new round.
  Pending, incomplete or ambiguous evidence cannot grant a verdict.
- **Report Editor** can adopt an eligible signed LLCR or CR result from Results Worksheet into
  Chapter 6, with a receipt linked to that engineering review and the exact report cells. A replaced
  source or changed report basis requires rechecking. Report adoption uses the confirmed
  measurements to populate the report. Regenerating a Word or Excel recording form uses the plan
  and produces a form ready for new entries.
- **Move to Closed** reviews the files currently under the bound Public Open folder. The engineer
  selects identified ordinary materials, uses **Review selection**, and confirms the resulting
  preview. Candidate DOCX/XLSX files must be in the applicable project area and contain the registered
  LTR and recognizable form content. Current required request materials must match the public copies.
  Readable root E-036 and E-176 copies without an LTR can stay without material selection when their
  actual bytes match both the bound sync record and the independent registered workspace template
  source at the same relative path. The complete archive manifest includes these copies.
  Extra unreviewed files block the whole-directory move. The move and recovery verify the exact
  approved manifest and current formal report evidence. Public Open sync keeps its own conflict rules.
- Validate these operations with synthetic data and isolated Open/Closed directories. Restart ConnLab
  with the same isolated database after moving, renaming, or deleting ordinary outputs. Rebuild from
  the confirmed inputs and verify fields, points, and totals in Word/Excel. Test same-name cancellation,
  approved replacement, and recovery using the original byte digests. Test submission with a reviewed
  replacement, a missing or changed required file, an unselected extra, and a change after preview.
  IR/DWV sources are checked again after workbook creation
  before publication. Older saved operations retain their original file approvals and cannot acquire
  IR/DWV generation simply by resuming after an upgrade.
- Historical Matrix rows identified as LLCR/CR only by their structured contact plan are recognized
  for formal form generation, even when the test-item label is nonstandard. Their saved historical
  point subsets remain readable; new Matrix versions use the project-wide point IDs.

```text
React frontend -> FastAPI routes -> application modules -> domain/interfaces
                                                        ^
                                                        |
                                             infrastructure adapters
```

- `backend/domain`: pure concepts and invariants.
- `backend/application`: use cases and orchestration through interfaces.
- `backend/infrastructure`: persistence, files, Office, processes, and platform adapters.
- `backend/modules`: cohesive bounded implementations.
- `backend/api`: thin transport and typed Pydantic v2 responses.
- `backend/shared`: only genuinely shared primitives.

Domain must not depend on API, UI, SQLAlchemy, Office, or concrete infrastructure. Routes and UI
handlers coordinate rather than absorb business rules. Prefer an existing deep module and public seam
over a new pass-through layer. Introduce an adapter seam only when behavior actually varies.

## Windows, files, and Office

- Keep Word/Excel/Outlook access behind infrastructure gateways or the existing Office facade.
- Prefer offline parsers such as `python-docx` and `openpyxl`; isolate `pywin32`/COM details.
- Release COM objects, file handles, temporary resources, and child processes deterministically.
- Keep blocking Office and filesystem work off the UI thread.
- Test development and packaged path resolution when resources or configuration change.
- Never overwrite an authoritative workbook or existing project folder without the explicit conflict
  and recovery policy authorized by the task.
- The retained legacy folder-generation path creates a missing folder or asks for whole-folder `Backup and Rebuild`
  when a sole existing official folder has verified project ownership. It does not select an update
  mode by comparing old business files, offer in-place updates, or route through rename/rebind choices.
  Explicit confirmation shows the old archive source and fresh authority-derived target; Cancel writes
  nothing. `Open` remains a separate action. Retained linking APIs can repair a same-project folder's
  `.connlab` identity manifest and local SQLite binding without rewriting business files.
  Linking never copies, renames, deletes, tree-hashes, or rewrites operator business files.
  Ordinary additions, edits, deletions, and file locks inside the official project folder do not change
  project identity; identity comes from the immutable `project_id`, registered DL number, configured
  workspace boundary, and manifest. Symlinks, junctions, reparse points, unreadable/foreign manifests,
  or identity changes during linking fail closed. The legacy Create action never mutates an adoptable
  existing folder and instead directs the operator to Link existing folder. Linking does not require
  the configured template source to remain reachable; template validation is deferred to a later
  create/rebuild operation. A manifest that changes to a different reviewed official-folder identity,
  even for the same project and DL number, wins the race and is preserved while linking fails closed.
  Retained SQLite paths are rechecked against the configured workspace boundary and expected child
  layout before they are treated as completed; no path below any project workspace may be reused as
  a generation template.
- Rebuilding an existing folder in that legacy path offers only `Backup and Rebuild`, which moves
  the reviewed inner business folder to `LTR/History/Folders/<old name + timestamp>` before creating
  a fresh folder from the configured template and latest confirmed authorities; old business files
  and subfolders stay in History and are never copied into the replacement. The new folder name follows
  the latest confirmed Basic Information, even when the archived folder had an older description.
  The LTR root, `Source Book`, and other root-level files remain in place. New operations
  cannot select legacy incremental continuation or delete/overwrite rebuild; already-persisted legacy
  journals may still resume those historical choices so interrupted releases remain recoverable.
  Ordinary preview and linking do not hash the business tree. New explicit archive/rebuild approval
  binds the sole active folder's filesystem identity and manifest, not its file bytes, descendant
  names, or descendant structure; historical content-bound journals retain their original recovery
  rules. If a retained manifest records the folder's filesystem identity, it must match before
  archival; older manifests without that field still require the indexed same-project/DL path and
  sole active folder; a missing or unreadable manifest blocks the new archive flow. Registered FileAsset
  sources inside the archive folder block generation before moving it. A new active sibling after the
  old folder moves blocks recovery. History names use the
  original folder name plus its local
  last-modification timestamp (`yyyyMMddHHmmss`), with collision suffixes.
- New official project folders use the latest confirmed Basic Information product description and
  test item, with existing Project/LTR/application-form fallbacks when absent. The registered LTR
  remains the DL-number authority. Unconfirmed Basic drafts never name official folders. The inner
  folder's descriptive name is mutable, not project identity. Retained relocation APIs support
  identity-checked rename/rebind and interrupted historical relocations; the Workbench Create folder
  entry no longer offers these granular choices. When an indexed folder already exists, that entry offers a
  reviewed whole-folder archive/rebuild in that indexed LTR workspace; a changed default save root
  cannot move the new folder elsewhere. A previously queued relocation with no recorded move may
  be superseded only after folder and manifest identity are rechecked; a moved relocation still
  requires its own recovery. Manual rebind requires a previously
  recorded stable folder identity; older manifests without that proof require manual review.
  Foreign or unreadable manifests, multiple active DL-prefixed folders, redirected paths, and
  changed preview context fail closed; historical operation snapshots are not rewritten.
- Include file, operation, and external-context details in actionable errors without exposing local
  paths unnecessarily in the UI.
- Project-folder required-form work files use an operation-isolated `data_dir/stage/<operation_id>`
  root; durable journal hashes, locks and recovery locations remain unchanged. Customer Feedback uses
  extended Windows paths throughout its filesystem/openpyxl boundary, including UNC inputs, rather
  than requiring a machine-wide long-path policy change. Returned/indexed paths keep their normal form.

## Technical baseline

- Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.x, SQLite, and pytest.
- React and TypeScript frontend with centralized typed API access.
- Windows and Microsoft Office integration where the workflow requires it.

Exact routes, DTOs, tables, and state shapes change frequently. Inspect `backend/api`, application
modules, migrations/models, frontend API types, and tests rather than maintaining a duplicate route or
schema catalog here.

## Change heuristics

- Preserve implemented business behavior and compatibility unless the request changes it.
- Prefer the smallest coherent behavioral change and reuse current seams.
- Do not introduce dependencies, generic workflow engines, future-scope abstractions, duplicate state
  channels, or framework migrations without a current demonstrated need.
- For structure changes, first establish a practical regression seam, then move responsibility without
  mixing unrelated behavior changes.

## Import Projects directory selection

Import Projects uses the Windows Common Item Dialog in single-folder filesystem mode,
owned by the foreground window. COM interfaces and returned path memory are released
on selection, cancellation and errors. The native dialog starts with compact, centered
bounds limited by its monitor work area; a temporary current-thread activation hook
applies sizing once and is removed when the dialog closes. Users can still resize it.
Routine setup, folder selection and checking do not display a browser progress overlay;
errors and decisions requiring input still display their existing dialog. Cancellation preserves the
existing Projects view; selecting a directory does not change the existing import
validation, copy, conflict or confirmation rules. Native-dialog failures retain the
existing manual path fallback. No dependencies or runtime installation were added.

## Project file generation

Workbench `Generate files` operates only in an existing trusted linked workspace. Its eight derived
file types have independent readiness and source tokens; Test Status requires only Confirmed Matrix.
The operation does not collect source materials, create project directories, or modify public-drive
or report rules. Existing files default to Skip. Explicit replacement stages a new artifact first,
retains a verified no-replace History/Files backup, and publishes without overwriting any reappeared
target. A dedicated per-file journal shares the canonical project writer lock; unfinished or damaged
recovery state fences other project writers until resolved. See
`docs/architecture/project_file_generation.md` for the protocol and verification boundaries.

## Settings resource validation freshness

Settings automatically revalidates its configured active file locations on entry and
when returning to the window. Repeated focus/visibility events are coalesced; full
Office/template checks and saves share a serial queue, without progress popups.
Ordinary folders are checked before slower Office resources. A failed check does not stop subsequent resources. Unconfigured, inactive and hidden
resource types are not automatically probed. Existing resource validators remain the
source of truth; a file's existence alone does not clear a structure/template error.

Editing a path or worksheet invalidates older UI results and preserves other unsaved
field drafts. Blur continues to save and validate without requiring Enter. Validation
persistence updates only validation fields when resource identity, path, active flag
and worksheet still match the checked configuration. A slow result cannot restore a
replaced path or worksheet. Background work stops queuing checks after leaving Settings.
Validation reads business resources without rewriting their contents; tests use isolated
SQLite and filesystem fixtures, with Office ports stubbed where required.


### Environment-specific default output and browser state

The explicit development and packaged entries select separate environments. Unconfigured
business output defaults use `D:\ConnLabDevFiles` and `D:\ConnLab` respectively, with lazy
`Projects`, `Materials`, and `TemporaryMaterials` children. Explicit saved locations remain
authoritative, including temporarily offline ones. Existing internal database/config/index/
log/cache locations stay in place. Runtime upload/temp files and browser drafts/recovery
are bound to the environment and actual database instance before business UI loading.
A changed backend/instance stops old business operations rather than adopting their state.
Shared physical external-file locks retain their existing domain. See
[development_storage_migration.md](development_storage_migration.md) for the path contract,
supported database replacement boundary, and this machine's finite retained-copy relocation.
