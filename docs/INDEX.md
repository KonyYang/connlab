# ConnLab documentation index

Choose an entry by the question at hand. The user's request sets scope. Use current code, tests,
configuration, Git state and observable file behavior to resolve discrepancies.

## Working with Codex

| I need to… | Start here |
| --- | --- |
| Describe a task or give acceptance feedback | [开场示例](../prompts/CODEX_START_PROMPT.md) · [中文使用指南](project_management/GPT6_ASTRA_USAGE_GUIDE.md) |
| Find project rules and verification expectations | [AGENTS.md](../AGENTS.md) · [Test commands](../README.md#verify) |
| Check active work | From primary run `py scripts/connlab_sol_task.py inspect --repo-root . --json` for [board](task_board.md) state |
| Select a tier, recover a task or handle a blocked transition | [Task workflow](project_management/SOL_NATIVE_WORKFLOW.md) |

The examples are optional. Only the workflow defines task operations. Keep task state in the primary
board through its writer.

## Product and engineering

| Question | Reference |
| --- | --- |
| Which data and modules own a business decision? | [Project context](PROJECT_CONTEXT.md) |
| How do Intake and Precheck fields map? | [Field compatibility](product_contracts/INTAKE_PRECHECK.md) |
| What should a substantive UI change preserve? | [Product](../PRODUCT.md) · [Design](../DESIGN.md) · [Tokens](../DESIGN.json) · [Frontend guide](FRONTEND_GUIDE.md) |
| How do I start and verify a development session? | [Local setup](../README.md#first-setup) · [Development storage](development_storage_migration.md) |
| How do runtime paths and releases work? | [Packaging notes](packaging_notes.md) |
| How do we retain prior decisions? | [Markdown management rules](markdown_management_rules.md) |

Inspect API routes, DTOs, database shapes and frontend state directly in code.

## Historical material

Use the [task history index](archive/TASK_HISTORY_INDEX.md) to find a specific past decision.
`docs/archive/**`, `docs/completed_plans/**`, `docs/lane_evidence/**` and legacy `tasks/**/*.md`
are historical. They do not activate tasks, set scope or override the current workflow.
