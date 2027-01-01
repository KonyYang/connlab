# ConnLab project instructions

The user's request defines the outcome. Check current code, tests and observable behavior before
accepting an assumption, including one in a prompt or an old plan. Explain material discrepancies.

## Start with the task

- For explanation, diagnosis, review or planning alone, inspect and report without editing or taking a slot.
- For changes, identify what the user can verify and what must stay unchanged. Make reversible
  technical decisions, implement, fix in-scope failures, review and verify through local delivery.
  No routine plan or step approval. If one approach fails, try another in scope. Finish independent
  parts and name any remaining blocker. Ask before substituting a different deliverable.
- Ask for a consequential unresolved business choice, material expansion, new external/destructive
  authority or an irreversible action. Explain the missing decision and its effect. Tool permissions
  still apply. If a skill causes a pause, cite its file and exact requirement.
- Preserve unrelated changes. Never silently reset, restore, stash, clean, rebase, push or delete work.
  Validate with isolated databases, fixtures and file copies. Deleting, rebuilding or overwriting real
  business files needs explicit authorization. Preserve a recoverable copy before replacement.

## Find the relevant context

Start with a bounded batch of `git status --short --branch`, `rg --files` and relevant symbol/test
searches. Resolve paths before opening files. Use UTF-8 for PowerShell text. Consult only what applies.

| When | Where to look |
| --- | --- |
| Changes, task status or recovery | From primary run `py scripts/connlab_sol_task.py inspect --repo-root . --json` for [board](docs/task_board.md) state. Use `--task-id ID` for one task. |
| Standard/high-risk work, board operations, recovery or worktree cleanup | Relevant section of the [task workflow](docs/project_management/SOL_NATIVE_WORKFLOW.md). Reuse the writer's structured result for routine transitions. |
| Product authority, architecture, Office or external files | [Project context](docs/PROJECT_CONTEXT.md) and the actual read/write paths |
| Substantive UI behavior or structure | [Product](PRODUCT.md), [design](DESIGN.md), [tokens](DESIGN.json) and [frontend guide](docs/FRONTEND_GUIDE.md). Skip the full set for literal changes. |
| Setup and running locally | [README](README.md). For startup, runtime paths, packaging or release use [packaging notes](docs/packaging_notes.md). |

Use archives, completed plans, lane evidence and legacy task files only for a specific past decision.
The user's selected model applies. Historical `sol_*` names are compatibility identifiers.

## Protect ConnLab's boundaries

- ConnLab is an offline Windows workbench for a connector laboratory. Project owns lifecycle and
  traceability. Matrix defines test execution. Records, reports, fees and approval packages derive
  from confirmed facts. Public-drive LTR and approved Word/Excel templates retain their authority
  until explicit migration. SQLite cannot silently replace them.
- Trace `frontend/src` → `backend/api` → `backend/application` → domain/interfaces ← infrastructure.
  Keep business decisions in the owning module, handlers thin, dependencies explicit and state in
  one channel. Keep domain independent of UI, API, SQLAlchemy, Office and concrete infrastructure.
- Keep filesystem and Office operations behind adapters. Release COM objects, handles, temporary
  resources and child processes deterministically. Preserve caller contracts unless explicitly changed.
  Reuse existing logic. Add dependencies or abstractions only for a current need.
- Keep AI review, multi-user permissions, LAN deployment and new execution persistence out of scope
  unless requested. Keep release output out of Git and packaging out of ordinary tasks.

## Work on the right task

Use the primary `scripts/connlab_sol_task.py` as sole board writer. Version 2 allows one main task
and one independent micro task. Register distinct clean branches/worktrees via primary
`scripts/run_task.ps1` with `-RepositoryRoot`, `-WorktreeRoot` and `-Slot main` or `-Slot micro`.
Reserve paths and shared resources before editing. Keep primary clean for serial integration.
Never activate a task branch's board copy or migrate a running legacy task. Name the ID for every write.
Follow [worktree retention rules](docs/project_management/SOL_NATIVE_WORKFLOW.md#worktree-and-output-retention)
before creating or reclaiming checkouts. Never create development worktrees inside generic `tmp`.

- **Micro** — localized and clear. Implement, self-review and run targeted checks.
- **Standard** — substantive work without high-risk factors. Plan, implement, self-review and run
  focused checks in one unit, then do a focused review and one complete QA pass for affected behavior.
- **High risk** — database/schema migration, permissions/security, authoritative external writes,
  destructive work, broad architecture changes or unresolved material product choices. Use independent
  Planner, Developer, Reviewer, QA and Integrator contexts with automatic handoffs.

At `ready_for_close` the slot remains occupied. In-scope feedback triggers `Revise` on the same ID.
Require explicit user confirmation for final Close. A completed `关闭` authorizes the board-only close
commit on `master` and guarded fast-forward publication of that exact HEAD to `origin/master`, unless
the user limits it to local closure. Cancellation and `CloseAndSubmit` never publish. Preserve local
commits if publication blocks. Never force a retry.

## Verify the result

- User-approved visual designs and interaction prototypes are the implementation and acceptance
  reference. Reopen and check the approved files before implementation. After implementation,
  compare screenshots of the running product with the approved design across the relevant
  interaction states and window sizes. Tests and builds do not replace visual acceptance.
  Correct clear discrepancies and verify again. Deliver comparison evidence and explain any
  remaining differences.
- Check the exact diff against the request, caller behavior, safety and scope. For substantive behavior
  changes, cover regressions at a practical public boundary and keep meaningful failing/passing evidence.
  Group related cases. For documentation check links and commands. Avoid tests tied to private details.
- For substantive business changes and bug fixes, assess whether exported diagnostics can identify
  the failed operation, stage and cause. Reuse existing diagnostics to fill gaps within scope.
  Preserve privacy, performance and business behavior. Verify the exported evidence when changing
  logging or diagnostic exports. Keep broader active diagnostics separate.
- For all Python QA selections and batches, use `python scripts/run_qa.py -- <pytest arguments>`
  with the fixed managed scratch parent. Never create per-batch artifact roots, put scratch in
  checkout `tmp` or Windows user Temp, or pass QA `--basetemp`. Keep required evidence outside
  disposable scratch, reuse valid completed evidence, and stop on disk-reserve refusal. Follow
  [managed QA storage](docs/operational/pytest_artifact_management.md).
- Run affected checks on the final edits. Use `.\scripts\run_tests.ps1` for the full non-Office gate,
  `-Suite Python` or `-Suite Frontend` for one side, and `-Suite Office` for installed Office.
  On this Windows host request narrow Vitest/esbuild permission up front and run tests and build
  sequentially. For other tools escalate on demonstrated need. Repeat only checks affected by changes or risk.
- Deliver a self-contained result in Chinese with changed paths, evidence, assumptions and remaining
  risks. Distinguish skipped and failed checks from passes, and same-agent review from independent review.
