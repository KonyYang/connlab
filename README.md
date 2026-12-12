# ConnLab

ConnLab is an offline Windows-first workbench for an electronic connector laboratory.
Project owns lifecycle and traceability. Matrix defines what to test. Records, reports, fee
evaluations and approval packages use those confirmed facts.

## Documentation read order

Start with the current request and check the relevant code and tests. Use the
[documentation index](docs/INDEX.md) to find the specific product or engineering reference you need.

- **Working with Codex** — [中文使用指南](docs/project_management/GPT6_ASTRA_USAGE_GUIDE.md)
  and [可复制的任务示例](prompts/CODEX_START_PROMPT.md).
- **Repository instructions** — [AGENTS.md](AGENTS.md) contains the durable project rules.
  The [workflow](docs/project_management/SOL_NATIVE_WORKFLOW.md) covers task operations and recovery.
- **Product work** — [project context](docs/PROJECT_CONTEXT.md) covers authority and ownership.
  [Frontend guidance](docs/FRONTEND_GUIDE.md) covers UI boundaries and verification.

The original intake path runs from Project through application form, Precheck and LTR to the
project folder. The Phase 11 foundation covers Project Workbench, Matrix and Approval Package.
Historical plans do not authorize new scope. AI review, multi-user permissions, LAN deployment and
a managed multi-user installer remain deferred unless explicitly requested.

## Requirements

Use Windows with Python 3.11 or newer, Node.js and npm. Installed Microsoft Office is needed for
workflows and integration tests that use Office automation.

## First setup

Run from the repository root. For development tests without the desktop shell, the lighter
`py -m pip install -e .[dev]` works in place of the first command. The example installs both extras for desktop development and tests.

```powershell
py -m pip install -e ".[dev,desktop]"
Set-Location frontend
npm install
Set-Location ..
```

Check the development configuration before starting. The backend initializes its configured SQLite
database on first engine use. `.\scripts\init_db.ps1` also writes to the configured database.
Use isolated data and output directories for verification.

Without a configured library or path overrides, development uses `data\connlab.sqlite3` and
`templates` under the repository, and `D:\ConnLabDevFiles\Projects` for project output.
Check `CONNLAB_LIBRARY_ROOT`, `CONNLAB_DATA_DIR`, `CONNLAB_DATABASE_PATH`, `CONNLAB_PROJECTS_DIR`,
`CONNLAB_TEMPLATES_DIR` and `CONNLAB_LOG_LEVEL` alongside the local configuration.
See [development storage](docs/development_storage_migration.md) for location and isolation rules.

## Run locally

Start a managed desktop session from the repository root. Closing the window stops the backend and
frontend processes it started.

```powershell
.\scripts\run_mvp_dev.ps1
```

For diagnostics, choose one of these modes. Separate windows have independent lifetimes.

| Mode | PowerShell command |
| --- | --- |
| Backend and frontend in separate windows | `.\scripts\run_mvp_dev.ps1 -SeparateWindows` |
| Include a third desktop window | `.\scripts\run_mvp_dev.ps1 -SeparateWindows -WithDesktopShell` |
| Start individual processes | `.\scripts\run_backend.ps1` and `.\scripts\run_frontend.ps1` in separate consoles, then optionally `.\scripts\run_desktop_shell.ps1` |

The standalone backend script expects `C:\PythonEnvs\connlab\.venv\Scripts\python.exe` with backend
dependencies installed. The managed desktop launcher uses `py`. Check which environment you are using.
For the browser, open the Vite URL printed by the frontend. It proxies `/api` to `http://127.0.0.1:8000`.

## Verify

Choose the checks that cover the change. From the repository root, [run_tests.ps1](scripts/run_tests.ps1)
runs each selected suite in order.

| Command | Coverage |
| --- | --- |
| `.\scripts\run_tests.ps1` | Non-Office Python suite, frontend tests, then production build |
| `.\scripts\run_tests.ps1 -Suite Python` | pytest excluding `office_integration` |
| `.\scripts\run_tests.ps1 -Suite Frontend` | Vitest followed by `tsc -b` and Vite build |
| `.\scripts\run_tests.ps1 -Suite Office` | Only `office_integration`, with a responsive local Office installation |

Python suites default to `C:\PythonEnvs\connlab\.venv\Scripts\python.exe`. To use the environment
set up above, pass its interpreter explicitly, for example
`.\scripts\run_tests.ps1 -Suite Python -PythonExe (py -c "import sys; print(sys.executable)")`.

Use [packaging notes](docs/packaging_notes.md) for release work. Two older references remain available for historical context.

- Frontend smoke checklist — [`docs\archive\validation_summaries\frontend_smoke_checklist.md`](docs/archive/validation_summaries/frontend_smoke_checklist.md)
- [Phase 5 UX decision](docs/archive/historical_plans/phase5_workbench_ux_decision.md)
