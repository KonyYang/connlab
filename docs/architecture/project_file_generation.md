# Generate files in an existing project workspace

`ProjectFileGenerationService` coordinates selected derived files independently of folder creation.
The entry requires an existing registered phase-one workspace whose configured boundary, project/DL
identity, manifest, and directory identities still match. It never creates a project workspace,
collects request materials, or changes public-drive naming, synchronization, submission, or reports.

The project file API sits under `/api/projects/{project_id}/project-folder/files`. GET previews
eight items and indicates whether the project has stored backups. POST `/start` accepts an
idempotent `request_id`, workspace token, and per-file token and action. GET
`/operations/{operation_id}` reports progress and confirms backup availability for that batch.
POST `/operations/{operation_id}/resume` resumes explicitly. Target and backup paths in the
response are relative to the linked workspace.

The dialog exposes one **Open backup** button when the server confirms a backup exists. POST
`/open-backup` opens the verified project's `History` folder. Explorer selects the verified
backup folder for an active or interrupted batch, or for a batch whose completion this dialog
observed. When the dialog only has a previously completed batch, Explorer opens `History` for
browsing earlier and legacy backups. File conditions and outcomes remain on their individual rows.
Requests can identify a batch by operation ID. The server resolves the folder.

| File | Required confirmed inputs |
| --- | --- |
| Customer Feedback Form | Basic Information, Matrix plan-date schedule, feedback template |
| Fee Form | Matrix, current Fee, Basic Information, fee template |
| Test Record | Matrix, Basic Information, configured DOCX template |
| Test Status | Matrix |
| Application Form | Proven selected archived Word source or byte-verified managed target, Basic Information, schedule |
| LLCR / CR Record | Relevant Matrix steps and explicit Matrix Point Profile |
| IR/DWV Record | Relevant Matrix steps, explicit electrical pairs, configured template; missing Basic produces warnings |

Readiness and tokens belong to each file. A missing prerequisite or ordinary generator failure does
not prevent independent selected files from completing. Explicitly skipped files stay skipped.
Existing targets default to skip. The Application Form offers **Overwrite**, **Back up**, and
**Cancel**. Back up retains the previous file in the normal dated History folder through
`replace_with_backup`, which also remains the replacement action for other files. Overwrite is
limited to an eligible, byte-verified Application Form. It retains the previous file only in
owned staging until the new Word file is published, verified and registered durably, then
discards that exact file. Cancel does not start the batch. A target collision
between selected kinds is rejected before dispatch. Tokens bind the selected authorities/templates,
target parent identity, and reviewed existing file hash/identity rather than unrelated outputs.

Application Form writes mapped fields from confirmed Basic Information and the confirmed Matrix
schedule into the project copy. It retains the Test Sample Information table from the selected Word
file. The sample table is excluded from field write-back using its headings, so its values and
controls do not affect generation. The header LTR identifies the bound project and must be verified.
Before publication, Create Files reopens the saved staging document and independently checks each
confirmed laboratory value in Section 2. For forms with native Word controls, changes are saved
to a separate DOCX before the write session closes. SaveAs2 returning is not an artifact
receipt. Verify Word's actual destination and wait briefly for the background save queue to
empty and the exact DOCX path to become readable while the document is open. Check that
path again after closing and before header processing. A mismatched path, absent artifact
or incomplete save fails generation and leaves the original untouched. The native reader checks Word's display
and independently reads visible Section 2 values in the saved package, including placeholders.
The operation freezes the five Section 2 inputs and the verified package fingerprint. Before
registration, it opens the published file at the actual Submitted Material path and checks each
confirmed value again. Controlled forms are opened read-only in a fresh Word session and the
visible package values are also checked. The result dialog identifies this final read explicitly.
Registration checks the same target identity and fingerprint. A fully matching rerun can retain its bytes.

If the published file fails verification, the receipt identifies the affected fields and records
the rollback intent before restoring the previous file. For a first generation the failed new
file is removed. A locked or independently changed target leaves recovery pending with its backup
retained. A successful readback is recorded before registration so recovery can finish an
interrupted registration against those exact bytes.

In the packaged runtime log, locate the Application Form operation ID and its stage and target
paths. The linked entries give the selected input and fingerprint, Word working file, native
save destination, published path, each confirmed and read-back laboratory value, and any
restoration outcome. The Word output log distinguishes its state before and after document
close and records the save queue and actual SaveAs2 destination. The isolated report PDF
preview also checks its own output before and after Word closes. A completed legacy receipt
retains its original verification description.
Basic Information offers one tests/specifications pair initially and can store any added pairs in order.
Older records present their existing two field values as one editable pair. Once explicitly edited,
confirmed pairs retain their association even when either cell contains line breaks or semicolons.
Word uses confirmed pairs in order. An incomplete pair or unmatched nonblank Word row is flagged
for review without clearing existing Word content. Each positional tests/specifications row can
be skipped independently. Missing confirmed inputs and safely skipped
Word targets retain their original values. A Word mutation
that cannot be verified is discarded, then replayed from a verified copy with that target excluded.
A Word session or save failure, unsafe source or unresolved identity still blocks publication.
Successful and unchanged counts and review items belong to the existing per-file operation receipt,
including for a successfully saved partial form. New receipts list updated and matched fields and
one-based testing requirement data rows separately. They retain the confirmed and independently
read Word values for Section 2 (also on a saved-value verification failure). A successful receipt
marks Test Sample Information as preserved. Older receipts retain their original counts. This receipt survives reopening the file dialog.
A newer saved receipt date is surfaced for confirmation. For
the verified selected request, an older system-generated copy can be replaced when its recorded
file hash still matches. A Word copy with manual edits is protected. Publication follows the
selected replacement action after field verification.

## Publication and recovery

The canonical project lock remains `data_dir/project_folder_generation`. A dedicated checksummed
`ProjectFileGenerationJournal` stores current and historical receipts under
`data_dir/project_file_generation`; it does not change the legacy v1 journal reader or schema.
The initial queued receipt contains its complete workspace and choices. Request replay searches both
current and historical receipts and rejects a different signature for the same request identity.

Before creating staging, the service saves the operation-owned directory intent. Staging lives under
the configured workspace root's `.connlab-file-staging/<operation_id>/<key>`, outside the LTR business
subtree and on the target volume. The publisher verifies file/directory identities, hashes, and
hard-link support before archival. Its frozen receipt precedes target mutation.

Each new replacement batch freezes a directory such as `LTR/History/2026-12-02_14-30-25/` and
the path for each archived file. Original file names stay intact unless a case-insensitive collision
requires a numeric suffix before the extension. The first archive goes into a receipt-owned
pending directory.
The publisher verifies the old file's identity and bytes before moving that directory into
`History`. A visible timestamp directory therefore contains an archived file when it first appears.
Later replacements in the batch use that same verified directory. The publisher verifies and
flushes the backup before publishing the staged file using exclusive hard-link creation.

Recovery retains the frozen directory and per-file names across restarts. Existing
`History/Files/<operation_id>/` backups stay at their original paths. Earlier unfinished receipts
continue to use their original layout. History and publication parents are identity checked. If a racing
unapproved file arrives during archival, the publisher retains it and stops for review.

Recovery resolves frozen publication and registration effects before rereading current sources.
Published outputs register from frozen lineage with existing `ProjectOutputRecord` rows and an
idempotent equality check; no database migration is needed. Overwrite records a separate cleanup
intent after that commit. Resuming can finish cleanup after an interruption without discarding
unverified bytes, republishing the document, or registering it again. Application Form generation
also removes its verified staging link after the commit. Overwrite recognizes staging links for the
same previous file left by earlier releases only when an intact completed receipt proves ownership. A crash after a database commit but before
receipt completion reuses that row. Completed items are never regenerated. A reappeared target,
changed/missing backup, changed parent, or staged bytes without durable file identity stops recovery
and retains all evidence. No automatic History or staging cleanup is introduced.

Queued/running/interrupted or damaged receipts fence registry, library/portability, Basic folder,
legacy generation, direct output and report writers under their existing project lock. Specific
file-lock errors can leave that item recoverable while other selected files finish; journal,
database or ownership uncertainty stops shared writes. Ordinary terminal failures yield completed
partial results and release the fence. Read-only status derives a dead or undispatched worker as
interrupted without mutating the receipt; the browser does not own continuation.
The non-mutating local/public folder-open actions retain registry visibility checks and remain
available during generation or recovery; they do not acquire a generation write slot.

## Verification and remaining risks

Focused tests exercise independent readiness, explicit skip, idempotency across history, target
collisions, real no-replace moves/hard links, same-byte inode replacement, parent replacement,
published registration retry, unknown staging and dead-worker projection. API tests reject client
paths and prove interrupted/damaged receipts block retained writers. Source tests use isolated
SQLite and real generated workbooks; Office boundaries use test writers where Office is unavailable.
Independent QA must also exercise fresh-process interruption and recovery with isolated SQLite and
files. Filesystems lacking stable identities, hard links, or atomic no-replace moves fail closed;
manual review is required for ownership that cannot be proved.
