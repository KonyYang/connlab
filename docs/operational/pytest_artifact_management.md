# Managed pytest artifacts

## Scope and storage

The original unreviewed proposal is retained at `a3999f4f`; do not cherry-pick its generic
`tmp` sweep. This replacement manages only disposable pytest fixture output. It does not
adopt, enumerate recursively, or clean existing `connlab/tmp`, `%TEMP%`, worktrees,
acceptance evidence, databases, business files, or interrupted business-write recovery data.

On Windows all ordinary QA batches now use the fixed parent
`C:\ConnLabQAScratch` (not the repository or Windows user Temp):

- `a`: ordinary pytest managed runs; `p`: compact path-budget fixtures.
- `t`: process-scoped `TEMP`, `TMP`, and `TMPDIR` for the pytest child.
- Each store uses independent, leased `run-*/scratch` paths under the same parent.
  The parent itself is never a pytest basetemp. The launcher refuses another
  overlapping official batch before it starts. Direct managed pytest sessions retain
  unique paths and leases.

Do not create per-batch managed roots or use `--basetemp` for QA. Use
`scripts/run_qa.py` for individual or grouped selections and `scripts/run_tests.ps1`
for the supported gate. Inherited custom test/portable/temp roots are replaced only
in the launcher child environment; there is no global Windows environment change.
The launcher records its PID, checkout and scratch path. Start a batch only when
both the scratch and checkout volumes have at least 15 GiB free on Windows
(2 GiB on other platforms). It checks again before creating batch scratch; the
pytest hook stops before the next test if either managed store or checkout falls
below the reserve. The reserve can be increased, not lowered. This is not an OS disk
quota: a single large running test or other process may still consume space.

Direct pytest with the Windows default also leases a distinct process Temp run during
pytest configuration. Prefer the launcher, which sets Temp before the child starts.
Explicit local CI/test roots are supported outside legacy destinations, but the direct
entry rejects managed roots and basetemp under a checkout's `tmp` or Windows user
`AppData\Local\Temp`. The official launcher rejects explicit basetemp even when
provided via pytest argument configuration. Existing isolated non-QA explicit basetemp
is caller-owned; the one pre-existing browser-release path `tmp/pytest-browser-release`
remains a narrow compatibility exception. Never pass a shared managed root or active
run container as basetemp.

## Lifecycle and deletion boundary

The root must be new/empty or already contain a valid `.connlab-pytest-root.json` ownership
record. Existing nonempty unmarked directories are refused, not automatically enrolled.
Each session gets a UUID-named `run-*` container and its own `scratch` basetemp. There is
no shared basetemp for concurrent pytest processes to erase.

The session holds an OS file lease until pytest configuration teardown completes, after
fixtures/session cleanup. A durable `.finished.json` record declares successful teardown
of the manager, including normal sessions whose tests failed. Abrupt termination does
not create that record: those runs remain for manual investigation, even after the OS
releases the lease. PID reuse and an old mtime never prove that a run is finished.

Before each default pytest session, retention considers only runs that:

- Have matching root/run/completion identities and no unexpected files beside `scratch`.
- Have a valid completion time older than seven days and no newer tree modification.
- Have no active lease, unreadable entry, unsafe ancestor, special file, or junction.
- Still have the same directory identity, ownership and contents at the pre-delete check.

Root/ancestor links and reparse points are refused. Wholly internal symlinks (such as
pytest's `*-current`) can be unlinked without traversal; escaping, cyclic or broken
links preserve the run. Windows junctions always preserve the run. Cleaners serialize
on a root maintenance lease. They delete scratch payload before ownership records,
so a locked payload leaves its records intact for a later safe retry.

Only these generated `scratch` payloads and then their known management files are deleted.
Unknown root entries are untouched. The seven-day rule does not apply to generic `tmp`
directories or files merely because their names resemble QA output.

Cleanup failures are printed to stderr and do not fail tests or the cleaner. A failure to
initialize a new session's storage is a setup error; continuing in an unintended location
would hide the disk-growth problem. A completion-record failure releases the lease but
retains the run as unfinished, with a diagnostic.

## Commands and compatibility

The supported Python gate calls the same QA launcher. Select focused batches through
the launcher, not a custom batch script. Keep JUnit XML, logs, screenshots and other
required acceptance receipts in a separately named task evidence location outside
the managed scratch stores, not in a pytest basetemp. Check planned/finished selections
before rerunning; a new checkout or task label alone does not justify repeating QA.

```powershell
# Focused batch (pytest options after --).
& 'C:\PythonEnvs\connlab\.venv\Scripts\python.exe' scripts/run_qa.py -- -q -p no:cacheprovider tests/unit/test_logging.py

# Full non-Office gate, when sufficient capacity and the change requires it.
.\scripts\run_tests.ps1 -Suite Python

# Inspect the three marked managed stores; preview is the default.
foreach ($store in 'a','p','t') {
    & 'C:\PythonEnvs\connlab\.venv\Scripts\python.exe' scripts/clean_tmp.py --root "C:\ConnLabQAScratch\$store" --dry-run
}

# Apply existing seven-day policy only to a verified managed store.
& 'C:\PythonEnvs\connlab\.venv\Scripts\python.exe' scripts/clean_tmp.py --root 'C:\ConnLabQAScratch\a' --delete
```

`--scratch-root` is for intentionally isolated acceptance stores, not a new root per batch.
`--min-free-gib` can raise the reserve. A nonzero launcher return means the batch failed,
was refused, or lacked capacity; it must not be treated as a passing QA receipt.
The launcher's OS-temp run is completed only on successful pytest exit; failed or crashed
batch temp retains its unfinished marker/lease history for review. Regular pytest
fixture stores keep the existing teardown-completion rules.

`--root` selects a marked store; `--tmp-dir` is a safe alias, not permission to sweep
arbitrary directories. `--retention-days` accepts a finite value of at least one day
(default seven); automatic retention always uses seven. `--quiet` keeps warnings
visible. Invalid CLI arguments fail normally; ordinary cleanup failures return zero.
The script uses no new dependencies and performs no application/Office/database startup.

## Verification and remaining limits

The public test seams are managed-run start/finish/cleanup, real pytest child sessions,
and the cleaner CLI. Acceptance uses only newly created isolated directories, including
real two-process pytest and QA launcher overlap, low-space rejection, Windows
lease/junction/open-file checks, metadata
corruption, preview/apply separation, failure/retry, and explicit-basetemp compatibility.

Historical storage is deliberately not migrated. A separate read-only inventory and User
approval are required before deleting any legacy output. Aborted sessions and unreadable,
modified or linked runs can accumulate until reviewed; the manager favors retention over
guessing. Evidence that must outlive the disposable retention window belongs outside the
managed root. This is a cooperative local test store, not a defense against an adversarial
process rewriting filesystem objects during deletion.
