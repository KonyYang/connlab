# ConnLab task workflow

This is the project's only detailed execution workflow. [AGENTS.md](../../AGENTS.md) sets project
boundaries. The [primary board](../task_board.md) holds task state. Its sole writer is
[scripts/connlab_sol_task.py](../../scripts/connlab_sol_task.py). The SOL filename and `sol_*`
identifiers preserve tooling compatibility. Keep model advice in the optional
[Chinese guide](GPT6_ASTRA_USAGE_GUIDE.md).

## User contract

For a change request, work through local delivery under the authority in AGENTS.md. A progress
update, plan, test run or bounded fix needs no separate approval. When a decision affects only part
of the work, continue the independent parts. Preserve the requested result and acceptance criteria.
Report unresolved identity conflicts, unsafe dirty state or repeated failures with the evidence
needed to proceed safely.

One main task and one independent micro task can be active. At `ready_for_close`, match the user's
intent to the correct task ID before acting. A new conversation never frees a slot.

| User intent | Action |
| --- | --- |
| Same-scope acceptance finding or adjustment | Run `Revise` before editing and continue the same task. |
| Explicit final `关闭` after acceptance | Use `Close` for that ID. See [completion](#completion) for the publication gate. |
| Explicit cancellation | Record `cancelled` locally. Preserve the branch and integrated work. |
| Close or cancel and start a specified replacement in the same request | Use `CloseAndSubmit`. It replaces one task in a single local transition without publication. |
| Unrelated micro request | Use the free micro slot only when paths, behavior and shared writes are independent. Otherwise leave it queued. |

If the user explicitly requires local-only closure, respect that limit. Public `Close` requests
publication for completed tasks. On version 2 the internal `close` command without `--publish-close`
commits the local transition only. Verify the result before reporting it.

## Choose the lightest safe tier

### Micro

Use for a localized, unambiguous change with no high-risk fact. Inspect, implement, self-review the
exact diff, run targeted checks and finish. No formal plan, role chain or independent QA is needed.

### Standard

For substantive work without high-risk facts, keep planning, implementation, self-review and targeted
Developer checks together. Follow with one focused review, any bounded fixes, then one complete QA pass
and integration. A finding returns to the same work unit. A separate pass by the same agent counts as
focused review. Label it accurately and reserve independent review claims for distinct contexts.

### High risk

Database/schema migration, permissions/security, authoritative external mutation, destructive behavior,
broad architecture changes and unresolved material product decisions require independent contexts.

```text
Planner -> Developer -> Reviewer -> QA -> Integrator -> finish
```

Delegate bounded roles with automatic, compact handoffs when the environment permits. Keep them inside
the task. If independent contexts are unavailable, report the missing check and continue only the work
that does not depend on it. Skills cannot waive required independence.

## Verification responsibilities

- **Developer** — use focused checks for feedback. For Standard and High-risk tasks leave the full
  matrix to QA. Rerun affected checks on the final edits.
- **Reviewer** — compare the exact diff with the request, scope, safety boundaries, regression risks
  and Developer evidence. Run only finding-specific or risk-focused checks.
- **QA** — on the clean reviewed state, run the complete set of relevant tests, build, typecheck and
  browser checks once. Omit unaffected categories. Never adjust fixtures or board data to force a pass.
- **Integrator** — verify subject, scope, evidence, Git parents/tree, cleanliness and actual integration.
  Stop integration on a deterministic blocker. Reuse valid evidence instead of repeating the matrix.

## Choose verification by impact

- Test the behavior a caller relies on. Keep meaningful RED/GREEN evidence for substantive changes.
  A group of related cases may exercise one behavior. Avoid assertions about private names, source
  wording, paths or CSS literals unless they are the supported contract.
- For Markdown, check relative links, referenced commands and the exact diff. For localized literals,
  check the affected surface. Broaden validation when a change crosses a boundary or a finding reveals
  a risk. Substantiate any claim that a failure predates this task with baseline evidence.
- Use the [test commands](../../README.md#verify) for the selected suites. Check the interpreter.
  On this Windows host Vitest and Vite build both launch esbuild. Request the narrow permission for
  each complete command up front and run them sequentially. For pytest temp directories, browsers
  and other child processes, use the ordinary boundary unless evidence shows more is required.
- Use skills for their actual task triggers. They do not create additional roles or approvals.
  Describe same-agent checks accurately. When asked for timing, distinguish measured command
  durations from approximate stage intervals and use existing timestamps.

## Board interface and recovery

From the primary repository root, inspect the control block without loading historical entries.

```powershell
py scripts/connlab_sol_task.py inspect --repo-root . --json
```

Add `--task-id ID` for one task. For version 2 use `active_tasks` to distinguish `running` from
`ready_for_close` for each ID. The top-level `state` only indicates occupancy. For path or resource
checks, read just the relevant `scope_paths` and `resources` from the primary control block.
Use the returned `board_sha256_after` as `-ExpectedBoardSha256`
(or `--expected-board-sha256`) for the next write. A mismatched hash requires inspecting the new
state and reconciling the intended action. Never retry a transition blindly.

Use the current primary [run_task.ps1](../../scripts/run_task.ps1) for `Submit`, `Revise`, `Close` and
`CloseAndSubmit`. Pass `-RepositoryRoot` pointing to primary and `-Task` naming the intended ID.
Use structured argument lists or serialized payloads for JSON. Request necessary access before known
Git permission failures. Use these internal commands for the corresponding operations.

- `inspect` reads current state and the next action.
- `submit` activates the request with its tier, scope and starting HEAD.
- `checkpoint` records one useful recovery point or typed blocker.
- `amend-scope` adjusts a running task's reserved paths. Version 2 permits Micro and Standard
  adjustments within the same behavior after checking peer overlap. Legacy version 1 permits only
  High-risk corrections. High-risk changes in either version require explicit user approval, a
  clean worktree and exact committed paths. They cannot pre-authorize future edits.
- `finish` verifies a clean, committed subject, scope and evidence. Version 2 also integrates it.
- `revise` records feedback, invalidates the previous report and returns the same ID to `running`.
- `close` records the user's decision and releases that ID. Public `Close` adds `--publish-close`.
- `close-and-submit` takes a decision and complete replacement request under one lock. It preserves
  the peer and rejects invalid state, identity, request, cleanliness or board hash before writing.
  Version 2 commits the board checkpoint. Version 1 keeps the caller-committed transition.

Follow the structured result and `next_action` for routine transitions. Revisit help or source for a
typed blocker or a workflow change. After interruption, reconcile Git status, diff and last useful
checkpoint with the board. Reuse completed steps and valid evidence. Avoid duplicate plans, role
microstates, prompt hashes and separate evidence files.

## Completion

`finish` records the exact task commit, changed paths, scope assessment, actual review and validation.
Verify the resulting state for that ID. Only user-confirmed Close or cancellation releases its slot.

For completed public Close, [the publication gate](../../scripts/connlab_publish_closed_task.py)
requires clean `master` at the expected HEAD, matching completed `last_closed`, a first-parent diff
containing only `docs/task_board.md` and upstream `origin/master`. Version 1 also requires an idle
board. The gate fetches, permits only ordinary fast-forward publication and verifies the advertised
SHA with `ls-remote`. On failure preserve the local close commit and report the blocker and pending
synchronization. Never force-push, rebase, reset, stash or clean to get through the gate.

## Lightweight parallel slots (version 2)

### Admission

- Run current primary scripts with the primary repository root. Linked worktrees resolve to that
  same authority. Use a separate named branch and clean checkout at primary HEAD for each task.
  `Submit` registers an existing checkout. Use `-WorktreeRoot <absolute path>` and `-Slot main`
  (any tier) or `-Slot micro` (Micro only). Duplicated slots and third tasks fail without writing.
- Reserve concrete repository-relative files or directories in `scope_paths`. Use
  `-ResourcesJson '["shared-write-target"]'` for shared writes (default `[]`). The writer rejects shared resource names and overlapping paths, including
  parent and child paths. Comparisons are case-insensitive. Never include
  `docs/task_board.md` in branch scope.
- Check semantic independence too. Separate files can still affect the same API or state. Keep
  shared databases and output folders exclusive. Use distinct ports and data for concurrent browser
  checks. Reassess independence before scope or resource changes. The writer rechecks final paths.

### Integration and recovery

- Keep primary clean for integration. Version 2 commits board changes under the common Git-directory
  lock. Other task worktrees may be dirty. Inspect a stale hash or occupied lock before proceeding.
- Run `finish` with the reviewed task HEAD committed and clean. Use `pending` for integration that
  has yet to run. The writer verifies scope and integrates with a normal `--no-ff` merge under the
  lock. If primary code changed since the merge base, merge current master into the task branch,
  review and rerun affected checks before resubmitting. Board-only updates preserve validation.
- After a crash between integration and board recording, the next `finish` recognizes the exact merge
  by parents, subject, tree and deterministic message. Preserve other partial states for inspection.
  If a board commit fails after a durable transition, verify and commit that board-only checkpoint
  under the shared lock before continuing. Never replay activation or integration. Successful
  transitions need no caller commit.
- Close, cancellation, revision and rollover apply only to the named ID. Cancellation leaves the
  worktree, branch and integrated code intact. Public Close holds the lock through the publication
  gate. Reconnection can resume the matching last close without another commit. An unintegrated peer
  permits publication. An integrated, unclosed peer (including one in revision) defers publication.
- Validate workflow changes in disposable repositories with local bare remotes. Check independent
  recovery, rejection of overlap or excess tasks without writes, completion alongside a dirty peer,
  rejection of stale validation and protection of other tasks during closure and publication.

### Legacy single-task boards

The first isolated Submit upgrades an idle version-1 board while retaining history and `last_closed`.
Never migrate a running legacy task. Finish and close it with the legacy interface. Worktrees are
optional there. Legacy Micro and Standard `scope_paths` guide discovery. Same-behavior additions need
exact diff reporting and `scope_ok` review. High-risk paths remain an exact allowlist.

## Worktree and output retention

Keep development worktrees out of generic `tmp`. Reuse a suitable idle checkout when possible.
Use managed locations for app worktrees and prefer `D:\PythonProject\connlab-worktrees` for manual
ones. Leave active checkouts in place.

After acceptance and explicit Close, check ownership and running processes, tracked, untracked and
ignored files, nested repositories and reparse points before reclaiming an unused checkout through
Git or the app. First preserve required databases, configuration and evidence outside it with verified
recovery information. Keep branches unless separately justified. Never force removal or bypass hooks.
Retain and report uncertain targets.

A seven-day retention window may apply only to verified disposable test output after task closure.
Classify worktrees, business files, databases, acceptance evidence, archives and interrupted-write
recovery data individually. A directory name or age cannot establish that it is safe to delete.
