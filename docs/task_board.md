# ConnLab Task Board

> Authority: the compact control block below. Workflow: `docs/project_management/SOL_NATIVE_WORKFLOW.md`.
> Version 1 keeps one active task; an idle isolated Submit upgrades to version 2 with one main
> task and one independent micro task. GPT-6 Astra runs routine stages until each task's final Close.

<!-- CONNLAB_EXECUTION_CONTROL_BEGIN -->
```json
{
  "schema": "connlab.sol-task-control",
  "version": 2,
  "mode": "sol_native",
  "wip_limit": 2,
  "last_closed": {
    "task_id": "TASK_REPORT_DIRECT_EDIT_AND_GENERATE",
    "tier": "high_risk",
    "subject": "46eb2fa898414cf24b2d249200e2c2e068e78a93",
    "summary": "Report 与 Workbench 直填、自动留存、一次确认及按当前内容生成工作稿",
    "disposition": "completed",
    "decision_ref": "用户明确批准仅在本地正式关闭 TASK_REPORT_DIRECT_EDIT_AND_GENERATE，保留全部验收资料、试用环境及后续跟踪事项，释放主任务名额。不推送，不启动后续专项。交付 tmp/ruf/neutral/Delivery-CN.html，独立复验 tmp/rta/RUI-FR-03-Review-CN.md。",
    "closed_at": "2026-12-30T02:54:08.923736Z"
  },
  "retained_history": [
    {
      "task_id": "TASK_361A_FEE_SUMMARY_ACCEPTANCE_CONTRACT",
      "tier": "standard",
      "closed_at": "2026-09-18T03:01:50.000000Z"
    },
    {
      "task_id": "TASK_PROJECT_FOLDER_FINALIZATION_ACCESS_COMPLETE",
      "tier": "high_risk",
      "closed_at": "2026-09-17T11:59:24.022479Z"
    },
    {
      "task_id": "TASK_LLCR_RESULT_SEMANTICS_20261023",
      "tier": "standard",
      "subject": "1c5c8a07701860d827ac0b0032e1040bf6b76a16",
      "summary": "Correct LLCR absolute resistance versus delta semantics without changing real reports",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed final Close after 261-test LLCR acceptance",
      "closed_at": "2026-10-22T23:55:52.392518Z"
    },
    {
      "task_id": "TASK_REPORT_CAPABILITIES_3_7_20261026",
      "tier": "high_risk",
      "subject": "41e6caed8dc1621d25065e0c54bfe1963922d3bf",
      "summary": "Report Workspace: persistent provenance, temperature/CR, mechanical appendices, photo slots and checked customer copies",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed closing the current Report Workspace capabilities 3-7 task on 2026-10-27.",
      "closed_at": "2026-10-26T23:47:10.164767Z"
    },
    {
      "task_id": "TASK_UNIFIED_PROJECT_LIBRARY_20261027",
      "tier": "high_risk",
      "subject": "f46aa1defba6442bcfe057fd976ef5566e4e577f",
      "summary": "Unified project library: managed batch intake, mutable titles, portable project data and offline takeover",
      "disposition": "completed",
      "decision_ref": "User explicitly requested closing this task, retaining local commits, with no push or publication.",
      "closed_at": "2026-10-27T23:03:07.142347Z"
    },
    {
      "task_id": "TASK_GROUP_COMPLETION_20261028",
      "tier": "high_risk",
      "subject": "5ad3ba35ac03251caf39e83396b18c3b7da09d78",
      "summary": "Group completion tracking and project registry summary",
      "disposition": "completed",
      "decision_ref": "用户确认关闭组别完成统计任务",
      "closed_at": "2026-10-27T23:53:40.876783Z"
    },
    {
      "task_id": "TASK_MECHANICAL_SUMMARY_TOOL_20261028",
      "tier": "standard",
      "subject": "b74f4d0847ed5be7cc42cba57b4438518d2ca4cf",
      "summary": "Standalone mechanical test summary tool",
      "disposition": "completed",
      "decision_ref": "用户确认关闭 Tools 独立机械 Summary 第一部分",
      "closed_at": "2026-10-28T14:02:09.933828Z"
    },
    {
      "task_id": "TASK_PROJECT_IMPORT_ENTRY_20261028",
      "tier": "standard",
      "subject": "a7a547ecde2b7b76247ee25c4c57a803b84300f3",
      "summary": "Consolidate project import entry under Projects",
      "disposition": "completed",
      "decision_ref": "User explicitly requested closing this task, retaining local commits, with no push or publication. Local close only; --publish-close intentionally omitted.",
      "closed_at": "2026-10-29T00:11:03.627184Z"
    },
    {
      "task_id": "TASK_IMPORT_PROJECTS_UX_20261029",
      "tier": "standard",
      "subject": "6f2b6f8ee517bd47df32b9daf06a09f1cc9ab373",
      "summary": "Simplify Import Projects selection, preview, results and restore entry",
      "disposition": "completed",
      "decision_ref": "User explicitly requested closing this completed task; preserve local commits. Existing no-push/no-publication instruction remains in force. Local close only; --publish-close omitted.",
      "closed_at": "2026-10-29T22:42:59.921841Z"
    },
    {
      "task_id": "TASK_EQUIPMENT_MERGED_TABLE_20261030",
      "tier": "standard",
      "subject": "33f26b1814b4ecca95614ea3d4f0fdfe755d1766",
      "summary": "Recognize horizontally merged equipment tables and explain reports without equipment tables",
      "disposition": "completed",
      "decision_ref": "User explicitly requested final Close of the completed equipment-table source-code repair after 123 passing tests and successful browser upload/download validation on 2026-10-30.",
      "closed_at": "2026-10-30T00:00:01.969757Z"
    },
    {
      "task_id": "TASK_EQUIPMENT_TABLE_FONT_20261030",
      "tier": "standard",
      "subject": "d1ee9f3c58be943f5ec4e7e6536e2e7020e93b7c",
      "summary": "Preserve equipment table typography after clearing and refilling cells",
      "disposition": "completed",
      "decision_ref": "User explicitly requested closing the current equipment-table font repair task after 127 affected tests, 164 release checks, and successful new-EXE validation of three real document scenarios.",
      "closed_at": "2026-10-30T05:59:50.377281Z"
    },
    {
      "task_id": "TASK_TOOLS_FOLDER_ENCRYPTION_20261030",
      "tier": "standard",
      "subject": "60b5f073724cd0d78e2168a1d1ad518d4e21eebf",
      "summary": "Batch encrypted Word/Excel copies from a selected folder without modifying originals",
      "disposition": "completed",
      "decision_ref": "User explicitly requested final task close after the Tools layout, encryption and copy refinements; final UI matrix 33 passed, production build and isolated browser checks completed.",
      "closed_at": "2026-10-31T08:53:23.134515Z"
    },
    {
      "task_id": "TASK_IMPORT_FLOW_COMPACT_20261030",
      "tier": "micro",
      "subject": "35c18660c16871513836c7fab9da4fdd50f6e726",
      "summary": "Simplify import controls and confirmation; return to full Projects",
      "disposition": "completed",
      "decision_ref": "User explicitly approved local close of prior task and start of full managed project import implementation; retain all commits and evidence; no push or publication.",
      "closed_at": "2026-10-31T21:21:46.655993Z"
    },
    {
      "task_id": "TASK_MANAGED_PROJECT_IMPORT_20261101",
      "tier": "standard",
      "subject": "4f9fe9fb08fb793000f7272a1f7508b662e1d5b4",
      "summary": "Imported projects use the standard project catalog and workbench with truthful completeness",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed task Close. Preserve local commits, isolated copies and acceptance records. Existing no-push/no-publication restriction remains in force; local close only, --publish-close omitted.",
      "closed_at": "2026-11-01T10:42:49.086984Z"
    },
    {
      "task_id": "TASK_BASIC_INFO_RESULT_DEFAULT_20261101",
      "tier": "micro",
      "subject": "23df9f3ae2701d83eca8db11d97c880109486892",
      "summary": "Default Basic Information Test Result to In progress",
      "disposition": "completed",
      "decision_ref": "User explicitly requested closing the current Basic Information field refinements task. Preserve local commits and acceptance records; existing no-push/no-publication restriction remains. Local close only; --publish-close omitted.",
      "closed_at": "2026-11-01T11:30:40.142659Z"
    },
    {
      "task_id": "TASK_GROUP_COMPLETION_DESCRIPTION_20261101",
      "tier": "high_risk",
      "subject": "bca6b7ebe4994480d6127976e81b84d31e42e6ee",
      "summary": "Compact group completion controls with saved descriptions",
      "disposition": "completed",
      "decision_ref": "User explicitly requested closing the current group completion description task. Preserve local commits, consistent development database backups and acceptance records. Existing no-push/no-publication restriction persists. Local close only; --publish-close omitted. Leave authorized running development backend unchanged.",
      "closed_at": "2026-11-01T14:02:54.674013Z"
    },
    {
      "task_id": "TASK_PROJECTS_DEFAULT_ONGOING_20261101",
      "tier": "micro",
      "subject": "3b473cc2cd203ebb2165eedd25fb7ae6789dfb19",
      "summary": "Default Projects view to On-going",
      "disposition": "completed",
      "decision_ref": "User explicitly authorized local closing of accepted Projects default On-going micro task to release App.test.tsx scope for the single-project import task. Retain commits and evidence; no push/publication; --publish-close omitted.",
      "closed_at": "2026-11-02T00:20:02.997114Z"
    },
    {
      "task_id": "TASK_SINGLE_PROJECT_IMPORT_20261102",
      "tier": "standard",
      "subject": "e02b11e8b06d58c6cbcdb0ddc729abc708d0f187",
      "summary": "Make Import Projects default to one complete project folder",
      "disposition": "completed",
      "decision_ref": "用户明确要求仅本地关闭单项目导入任务，不推送、不发布",
      "closed_at": "2026-11-02T10:21:08.363527Z"
    },
    {
      "task_id": "TASK_LTR_REMARKS_DEFAULT_20261102",
      "tier": "high_risk",
      "subject": "dba951276d3da39cdda78039804087bb95e53c3d",
      "summary": "Correct Remarks PO defaults for Basic Information and LTR registration",
      "disposition": "completed",
      "decision_ref": "用户明确要求仅本地关闭，不推送、不发布",
      "closed_at": "2026-11-02T10:32:44.622761Z"
    },
    {
      "task_id": "TASK_PUBLIC_PROJECT_PATHS_20261102",
      "tier": "high_risk",
      "subject": "2732e17a4a683d9332c6156ed13bfae99d95c105",
      "summary": "Correct public project folder names",
      "disposition": "completed",
      "decision_ref": "User authorized local close only; no push or publication.",
      "closed_at": "2026-11-02T23:01:39.946185Z"
    },
    {
      "task_id": "TASK_PUBLIC_PARTIAL_SYNC_20261103",
      "tier": "high_risk",
      "subject": "0429140e295d23a064249c9ee58c1d1d05f752b8",
      "summary": "Safely synchronize non-conflicting project files",
      "disposition": "completed",
      "decision_ref": "User requested local close only; no push or publication.",
      "closed_at": "2026-11-02T23:27:01.838552Z"
    },
    {
      "task_id": "TASK_SAMPLE_DEPOSITION_20261102",
      "tier": "micro",
      "subject": "8fabcd24c0aadae48e40de816a67723e7141f00f",
      "summary": "Shorten automatic sample deposition",
      "disposition": "completed",
      "decision_ref": "User requested local close only; no push or publication.",
      "closed_at": "2026-11-02T23:35:38.490026Z"
    },
    {
      "task_id": "TASK_PUBLIC_EXISTING_DIRS_20261103",
      "tier": "high_risk",
      "subject": "f3248ad35b3ffc8b35b81699742af9764ce20f3d",
      "summary": "Require existing public root and year directories",
      "disposition": "completed",
      "decision_ref": "User requested local close only; no push or publication.",
      "closed_at": "2026-11-02T23:42:25.372915Z"
    },
    {
      "task_id": "TASK_PUBLIC_FOLDER_MESSAGE_20261103",
      "tier": "standard",
      "subject": "84899bf91a10467347cb0853c007c1fc379341d2",
      "summary": "Clarify missing public folder guidance",
      "disposition": "completed",
      "decision_ref": "User requested local close only; no push or publication.",
      "closed_at": "2026-11-03T00:09:00.843899Z"
    },
    {
      "task_id": "TASK_OPEN_PUBLIC_FOLDER_20261103",
      "tier": "standard",
      "subject": "5b3d1b53952cc54d0197cde01865fe5c2c584428",
      "summary": "Open synced public project folder",
      "disposition": "completed",
      "decision_ref": "User explicitly requested local close only, no push or publication.",
      "closed_at": "2026-11-03T10:09:11.879533Z"
    },
    {
      "task_id": "TASK_PUBLIC_SYNC_CURRENT_20261103",
      "tier": "standard",
      "subject": "8ed113d0f9e0b4062d42ebb4844da5b4df1ab855",
      "summary": "Show public folder for current and partial sync",
      "disposition": "completed",
      "decision_ref": "User requested local close only; no push or publication.",
      "closed_at": "2026-11-03T15:06:34.859125Z"
    },
    {
      "task_id": "TASK_SIDEBAR_PROJECT_FOLDER_20261103",
      "tier": "standard",
      "subject": "6c32846fcb3ba56ecc18a16c601717dc8415b888",
      "summary": "Open current project folder from sidebar",
      "disposition": "completed",
      "decision_ref": "User explicitly requested local close of both ready_for_close tasks; preserve commits and do not push or publish.",
      "closed_at": "2026-11-04T22:22:07.622933Z"
    },
    {
      "task_id": "TASK_IMPORT_RECYCLE_CONSISTENCY_20261105",
      "tier": "micro",
      "subject": "e1e8a2a8f47d19cd4e85aa8d51e570abf9fad8cb",
      "summary": "Give imported projects the same Recycle action as local projects",
      "disposition": "completed",
      "decision_ref": "User explicitly requested local close of both ready_for_close tasks; preserve commits and do not push or publish.",
      "closed_at": "2026-11-04T22:22:16.639026Z"
    },
    {
      "task_id": "TASK_ONE_CLICK_PROJECT_INTAKE_20261105",
      "tier": "standard",
      "subject": "30c36e4190ce947ee1823a11945e713eb43c9cf7",
      "summary": "Receive or restore one project from a folder with one normal action",
      "disposition": "completed",
      "decision_ref": "User explicitly authorized closing the task and pushing current master to origin/master on 2026-11-05.",
      "closed_at": "2026-11-05T00:05:55.274746Z"
    },
    {
      "task_id": "TASK_DIRECT_PROJECT_IMPORT_20261105",
      "tier": "standard",
      "subject": "18ebdc74d9f8d88621d1ed36c6508e7f385806e2",
      "summary": "Open the native project-folder picker directly from Projects and show import UI only for exceptions or recovery.",
      "disposition": "completed",
      "decision_ref": "White 已验收：受影响测试 89/89 通过，TypeScript tsc -b 0 错误；Vite 生产构建由 White 在本机无沙箱环境复核通过（EXIT=0, built in 2.03s）。保留既有 commits；仅本地关闭，不推送、不发布。",
      "closed_at": "2026-11-05T05:55:31.532314Z"
    },
    {
      "task_id": "TASK_LTR_EXCEL_SAVE_20261105",
      "tier": "high_risk",
      "subject": "74607313ae834e84997b13fb0368eba0b30c114c",
      "summary": "Fix LTR workbook save after Excel data recovery open",
      "disposition": "completed",
      "decision_ref": "User explicitly authorized local Close of completed LTR Excel Save fix and starting temporary-to-formal conversion; preserve commits, no push or publication.",
      "closed_at": "2026-11-05T14:15:10.369920Z"
    },
    {
      "task_id": "TASK_TEMPORARY_FORMAL_20261105",
      "tier": "high_risk",
      "subject": "ee9f7f990efb37f7e2f3e5c4596519eeb39eaeec",
      "summary": "Register a formal LTR on an existing temporary project without losing its data",
      "disposition": "completed",
      "decision_ref": "User requested closing the current task. Local close only under persistent no-push/no-publication instruction; latest draft and folder redesign remains discussion only.",
      "closed_at": "2026-11-05T23:57:51.361754Z"
    },
    {
      "task_id": "TASK_MECHANICAL_FOLDER_20261106",
      "tier": "standard",
      "subject": "b5328e733c43919772ec6ace460755a0a8ce3711",
      "summary": "Generate mechanical summaries from a folder with evidence-bound review and approved layouts",
      "disposition": "completed",
      "decision_ref": "User explicitly requested closing the completed mechanical folder summary task. Preserve local commits; no push or publication under the persistent session preference.",
      "closed_at": "2026-11-06T05:01:56.900493Z"
    },
    {
      "task_id": "TASK_MATERIALS_TOOLS_20261106",
      "tier": "high_risk",
      "subject": "5c8ced47830f878bde55c8daec5d742c2d69fef1",
      "summary": "Replace temporary-project creation with material folders and standalone Matrix/Fee tools",
      "disposition": "cancelled",
      "decision_ref": "User requested closing the current task on 2026-11-07. Stop before final independent review, QA and integration. Preserve development commit 5f5361faf4839e7628488058454366a7a8275912 on codex/materials-tools-20261106 and its worktree. Local close only; no push or publication; not accepted as complete.",
      "closed_at": "2026-11-06T16:06:14.113769Z"
    },
    {
      "task_id": "TASK_MATERIALS_TOOLS_20261107",
      "tier": "high_risk",
      "subject": "98cce66f778d6ef98fc09b1fc403edd8af1c5fd7",
      "summary": "Resume materials saving and standalone Matrix/Fee tools final review and local integration",
      "disposition": "completed",
      "decision_ref": "User explicitly requested closing the completed materials saving and standalone Matrix/Fee tools task on 2026-11-07. Preserve integrated local commits. Persistent local-only instruction remains: no push or publication; publish-close intentionally omitted.",
      "closed_at": "2026-11-06T21:01:34.514404Z"
    },
    {
      "task_id": "TASK_REPORT_TOOLS_BRIDGE_20261107",
      "tier": "standard",
      "subject": "ea7434e293ab61d3522857368748e8297b77d70e",
      "summary": "Unify report working copy and bridge reviewed mechanical/temperature Tools outputs into Report",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed closing the completed report working-copy and Tools bridge task, including native Word visual acceptance. Preserve all local commits; no push or publication. Local close only; --publish-close intentionally omitted.",
      "closed_at": "2026-11-06T21:58:12.773252Z"
    },
    {
      "task_id": "TASK_REPORT_BATCH_ASSEMBLY_20261107",
      "tier": "standard",
      "subject": "a2c926a3bec1b9711b9de69285fad92ced895595",
      "summary": "Report batch 3: controlled evidence inventory, Matrix coverage and one-copy batch assembly",
      "disposition": "completed",
      "decision_ref": "User explicitly accepted and closed batch 3 and authorized starting batch 4. Preserve local commits; no push, publication or real business file changes.",
      "closed_at": "2026-11-07T01:23:17.767261Z"
    },
    {
      "task_id": "TASK_REPORT_RESULT_SEMANTICS_20261107",
      "tier": "high_risk",
      "subject": "3b5e4bed89210e4cbbcf4827a3963f2d63b963e6",
      "summary": "Report automation batch 4: scoped electrical/qualitative and related-report evidence, precise fact roles and multistage semantics.",
      "disposition": "completed",
      "decision_ref": "User accepted batch 4 and explicitly requested task closure; retain local commits and preserve the existing no-push instruction.",
      "closed_at": "2026-11-07T02:47:48.494929Z"
    },
    {
      "task_id": "TASK_REPORT_TEMPLATE_PHOTOS_PREVIEW_20261107",
      "tier": "high_risk",
      "subject": "15000413ef8899eaaac44f65d5a9f2061cde9c9b",
      "summary": "Report automation batch 5: approved-original coverage, batch photo candidates and confirmation, figure numbering/reference checks, and version-bound Word visual preview.",
      "disposition": "cancelled",
      "decision_ref": "User explicitly requested task closure while batch 5 remains unfinished. Stop implementation; retain 12 modified and 13 untracked files in isolated worktree and all test evidence. No integration, deletion, reset, restore, stash or push. Final QA, browser and Word visual acceptance remain incomplete.",
      "closed_at": "2026-11-07T03:39:19.537465Z"
    },
    {
      "task_id": "TASK_REPORT_TEMPLATE_PHOTOS_PREVIEW_20261107",
      "tier": "high_risk",
      "subject": "d22ae1f5bb5ba104e0d78bd144dc669117c2f30b",
      "summary": "Report automation batch 5: approved-original coverage, batch photo candidates and confirmation, figure numbering/reference checks, and version-bound Word visual preview.",
      "disposition": "cancelled",
      "decision_ref": "User explicitly requested task closure on 2026-11-07. Stop batch 5 before final browser and all-page Word acceptance and integration. Preserve clean candidate 360d100ee330e9c06168dd1daea7de8c641d74e4 in the isolated resumed branch and all test evidence. QA reports 288 Python and 137 frontend tests passed plus build; full acceptance remains incomplete. No integration, push, cleanup or real file changes.",
      "closed_at": "2026-11-07T04:14:15.094568Z"
    },
    {
      "task_id": "TASK_REPORT_TEMPLATE_PHOTOS_PREVIEW_20261107",
      "tier": "high_risk",
      "subject": "15d9208be47f26f1b0354d3f04aab55c779f9eb8",
      "summary": "Report automation batch 5: approved-original coverage, batch photo candidates and confirmation, figure numbering/reference checks, and version-bound Word visual preview.",
      "disposition": "completed",
      "decision_ref": "User explicitly authorized autonomous acceptance and local close after batch5 completion. Independent code review, QA matrices, actual publicUI/API and all63 final Word pages passed; bounded pagination repair approved and verified. Preserve all local commits/evidence; no push or publication; publish-close intentionally omitted.",
      "closed_at": "2026-11-07T05:05:58.880106Z"
    },
    {
      "task_id": "TASK_REPORT_DELIVERY_CONTROLLED_SAVE_20261107",
      "tier": "high_risk",
      "subject": "81b6934643cce76f748770343e9a717c0527ac14",
      "summary": "Report batch 6 part 1: exact-version delivery checks and controlled Internal/Customer save through existing History protections",
      "disposition": "completed",
      "decision_ref": "User explicitly authorized autonomous acceptance and local completed close of batch6 part1. Independent Reviewer, QA, actual UI/API, all9 native Word pages, real file-lock partial/save/restart/resume, raw target/History identities and source preservation passed. Independent Integrator performed verified serial local merge. Preserve all commits/evidence; no push or formal issuance; publish-close intentionally omitted.",
      "closed_at": "2026-11-07T07:19:39.211426Z"
    },
    {
      "task_id": "TASK_FOLDER_PARTIAL_GENERATION_20261107",
      "tier": "high_risk",
      "subject": "78e416e2ac95c24480af368b03b36c9da4b83325",
      "summary": "Generate independent project folder outputs despite individual artifact failures and summarize missing outputs",
      "disposition": "completed",
      "decision_ref": "User explicitly requested closing current task locally only on 2026-11-08. Preserve integrated partial-generation fix, all API test repairs, package and evidence. No push or publication; publish-close intentionally omitted.",
      "closed_at": "2026-11-08T01:38:18.677248Z"
    },
    {
      "task_id": "TASK_REPORT_EXISTING_TARGET_SELECTION_20261108",
      "tier": "standard",
      "subject": "ee78bf1e7b56c88af4253f95271a59320639ffca",
      "summary": "Make existing report result and appendix targeting discoverable and editable in the batch UI",
      "disposition": "completed",
      "decision_ref": "User requested acceptance and local Close only, preserving commits without push. Acceptance passed: integrated bytes and raw evidence match; 19 focused regressions passed, prior 145 frontend and 15 backend tests plus isolated browser/file acceptance verified; no blocking Standards or Spec findings. No real report, template or project material modified. Publication explicitly not authorized.",
      "closed_at": "2026-11-08T02:18:00.842368Z"
    },
    {
      "task_id": "TASK_SAVE_MATERIALS_DIALOG_STYLE_20261108",
      "tier": "micro",
      "subject": "382d52a644bb597d470722d4c1faa45d76f0697d",
      "summary": "Unify Save materials dialog with existing ConnLab visual styles",
      "disposition": "completed",
      "decision_ref": "User explicitly permits closing previous Save materials style task while continuing Import Projects picker optimization. Close locally and preserve integrated style, screenshot and validation evidence; no push or release in current work.",
      "closed_at": "2026-11-08T10:41:16.238599Z"
    },
    {
      "task_id": "TASK_IMPORT_FOLDER_PICKER_20261108",
      "tier": "standard",
      "subject": "ac2289143f8c833474bc1ffa41bd5e8e410f1604",
      "summary": "Modernize Import Projects folder selection and show immediate progress",
      "disposition": "completed",
      "decision_ref": "User explicitly requested local-only close of the current task on 2026-11-08; retain integrated code and validation evidence, including the documented native-window screenshot limitation. No push, no publication; publish-close intentionally omitted.",
      "closed_at": "2026-11-08T11:30:42.405240Z"
    },
    {
      "task_id": "TASK_IMPORT_PICKER_COMPACT_20261108",
      "tier": "standard",
      "subject": "309f00ab040687e5bf2c4bdedadc748f1089ffec",
      "summary": "Hide routine import progress overlays and size folder picker compactly",
      "disposition": "completed",
      "decision_ref": "User explicitly requests local-only close of compact picker task then settings automatic validation repair. Preserve commits and evidence; no push or publication.",
      "closed_at": "2026-11-08T11:56:20.017340Z"
    },
    {
      "task_id": "TASK_SETTINGS_AUTO_VALIDATION_20261108",
      "tier": "standard",
      "subject": "cfee828966377665d366bbdd552278a06f86c3b9",
      "summary": "Automatically refresh Settings validation without stale results overwriting edits",
      "disposition": "completed",
      "decision_ref": "User requested closing the completed Settings automatic validation task. Preserve integrated code and verification records; local-only, no push or publication; publish-close intentionally omitted.",
      "closed_at": "2026-11-08T12:22:25.508029Z"
    },
    {
      "task_id": "TASK_CLOSE_PROJECT_DIALOG_20261108",
      "tier": "standard",
      "subject": "5746b66eff7de83ff0f05323b203ec07710ce850",
      "summary": "Simplify and unify the Close project confirmation dialog",
      "disposition": "completed",
      "decision_ref": "User explicitly requested closing the current task locally only, with no push or publication. Preserve integrated code and validation records; publish-close intentionally omitted.",
      "closed_at": "2026-11-08T14:30:53.965058Z"
    },
    {
      "task_id": "TASK_REOPEN_PROJECT_ACTION_20261108",
      "tier": "standard",
      "subject": "23988f3e200cf4fab0915d920b4a0dda2a649c2c",
      "summary": "One-click Reopen project action without a reason form",
      "disposition": "completed",
      "decision_ref": "User explicitly requested closing the current task locally only, with no push or publication. Preserve integrated code and validation records; publish-close intentionally omitted.",
      "closed_at": "2026-11-08T14:58:17.746469Z"
    },
    {
      "task_id": "TASK_REMOVE_WORKBENCH_ACTIONS_TOGGLE_20261108",
      "tier": "micro",
      "subject": "28dd24ab9e5414dbcbcde1218c663a1be7077dfd",
      "summary": "Remove Hide/Show Actions toggle and keep Workbench action panels visible",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed closing this completed task. Persistent local-only instruction applies: preserve integrated code and validation, no push or publication; publish-close intentionally omitted.",
      "closed_at": "2026-11-08T15:30:23.201007Z"
    },
    {
      "task_id": "TASK_P3_STORAGE_MAINTENANCE_20261108",
      "tier": "high_risk",
      "subject": "b45a46f7d5b45cd9fa8000f437d1e6d15b613524",
      "summary": "Safely reclaim closed development copies and document minimal retention rules",
      "disposition": "completed",
      "decision_ref": "User explicitly accepted P3 maintenance and requested local Close, preserving all local commits without push. No publication authorized; --publish-close omitted.",
      "closed_at": "2026-11-08T22:02:43.332269Z"
    },
    {
      "task_id": "TASK_LTR_INFORMATION_WITHOUT_MATRIX_20261109",
      "tier": "micro",
      "subject": "760e90988ca3edd9cee7fc8a16f46375c2dceb48",
      "summary": "Show LTR Information before Matrix confirmation",
      "disposition": "completed",
      "decision_ref": "User explicitly authorized closing the completed LTR Information task locally before starting phase-one folder separation implementation. Preserve commits and evidence; no push or publication.",
      "closed_at": "2026-11-09T14:27:46.097903Z"
    },
    {
      "task_id": "TASK_PROJECT_FOLDER_BASIC_PHASE1_20261109",
      "tier": "high_risk",
      "subject": "461f7e7f54cc90bb89508e82d3ae4fed57ff8449",
      "summary": "Separate basic project folder creation and preserve public folder identity",
      "disposition": "completed",
      "decision_ref": "User explicitly requested final Close of the completed phase-one project-folder creation separation task after local integration and acceptance. Existing no-push/no-publication instruction remains in force: local close only, no publish-close flag. Preserve local commits, workspaces and acceptance evidence; no real business/public-drive mutations.",
      "closed_at": "2026-11-09T23:32:38.617342Z"
    },
    {
      "task_id": "TASK_QA_TEMP_RETENTION_SAFE_20261110",
      "tier": "high_risk",
      "subject": "9c169b8a8863dac4e5446a0217cd587b565122a0",
      "summary": "Manage isolated pytest artifacts on D with completed-run-only seven-day retention",
      "disposition": "completed",
      "decision_ref": "User confirmed final Close after local integration. Preserve all local commits and acceptance evidence; existing no-push/no-publication restriction remains in force. The User explicitly approved same-context self-review, automated tests and isolated acceptance instead of independent checks. Close locally only; --publish-close intentionally omitted. No real legacy cleanup or business-file operations.",
      "closed_at": "2026-11-09T23:59:43.167424Z"
    },
    {
      "task_id": "TASK_PROJECT_FILE_GENERATION_PHASE2_20261110",
      "tier": "high_risk",
      "subject": "6cd6ec7b5da9b0f4a5d23c2abbe84e3b46fa2683",
      "summary": "Independent Generate files with per-file prerequisites, protected replacement, recovery and isolated validation",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed final Close after accepted local integration. Close this task locally only; retain all product commits and acceptance evidence. The explicit no-push/no-publication restriction persists, and --publish-close is intentionally omitted. No real business files, public drive, database, application startup or release operation.",
      "closed_at": "2026-11-10T11:34:39.845485Z"
    },
    {
      "task_id": "TASK_DELETE_PROJECT_DIALOG_COMPACT_20261112",
      "tier": "micro",
      "subject": "3a7ac9a1a43fb8837179cb3dc91b96e94bc78960",
      "summary": "Compact Delete project confirmation using established dialog styling",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed closing the completed deletion confirmation dialog task locally only. Preserve implementation commits and acceptance evidence. Do not push or publish; --publish-close is intentionally omitted. Leave the separate existing-project-admission task unchanged. No business file or database operations.",
      "closed_at": "2026-11-11T22:25:15.103411Z"
    },
    {
      "task_id": "TASK_EXISTING_PROJECT_ADMISSION_20261111",
      "tier": "high_risk",
      "subject": "edbbf91472355cf4ee19f57e1a483793a56bdc6b",
      "summary": "Single-project existing-project adoption with authoritative LTR reuse, starter Matrix, stable identity, and automatic portable snapshots",
      "disposition": "completed",
      "decision_ref": "User conditionally authorized local Close of Add Existing Project once completion was verified. Verified ready_for_close, successful validation/review records, and implementation/integration retained in current master. Close locally only, preserve code and acceptance evidence. No push or publication; --publish-close intentionally omitted. No business files or databases are modified.",
      "closed_at": "2026-11-11T23:27:15.967530Z"
    },
    {
      "task_id": "TASK_DELETE_CONFIRMATION_MINIMAL_20261112",
      "tier": "micro",
      "subject": "73f526ce1b7b1b993e27901ad1e5359f61d26302",
      "summary": "Reduce deletion confirmation to project number, description and two actions",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed local Close of the completed minimal deletion confirmation task. Preserve implementation and acceptance evidence. No push or publication; --publish-close intentionally omitted. No business files or database operations.",
      "closed_at": "2026-11-11T23:46:50.999417Z"
    },
    {
      "task_id": "TASK_DATABASE_INIT_RACE_20261112",
      "tier": "high_risk",
      "subject": "48a5f3bf408ecbce6ab5f2600329b8d817117ede",
      "summary": "Fix repeated SQLite migration and concurrent cold database initialization; assess existing-project admission UX",
      "disposition": "completed",
      "decision_ref": "User accepted and explicitly closed this materials library task. Preserve all local commits and validation records. NO push or publication; --publish-close deliberately omitted. No cleanup of business data or test evidence/worktrees.",
      "closed_at": "2026-11-14T05:00:54.099923Z"
    },
    {
      "task_id": "TASK_LIBRARY_REPORT_SHORTCUTS_20261114",
      "tier": "high_risk",
      "subject": "2fdbceb3d48cf8ff34cac28682731f6bae759cca",
      "summary": "Common internal/customer report shortcuts and explicit Workbench-bound copy context",
      "disposition": "completed",
      "decision_ref": "User accepted and explicitly closed common internal/customer report shortcuts and Workbench copy target task. Preserve all local implementation commits, task worktree, isolated databases, test folders and validation evidence, including real Word/Excel UI edits and four explicitly unverified symlink cases. Only verified isolated demo processes on5211/8831 were stopped;17 test material files retain identical SHA256. NO push or publication; --publish-close deliberately omitted. No business-data mutation or cleanup.",
      "closed_at": "2026-11-14T13:34:48.468379Z"
    },
    {
      "task_id": "TASK_MATERIAL_LIBRARY_SETTINGS_20261115",
      "tier": "standard",
      "subject": "7576b56a0758b19e8e0c479dc421a5f3d585da36",
      "summary": "Centralize Receive save location in Settings and simplify daily material browsing",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed local Close of the current task only. Preserve implementation commits 7576b56a and a20176c1, task worktree and all validation evidence. Do not push or publish; --publish-close intentionally omitted. No cleanup, file moves or business data operations.",
      "closed_at": "2026-11-15T08:30:59.434998Z"
    },
    {
      "task_id": "TASK_MATERIAL_ARCHIVE_20261116",
      "tier": "high_risk",
      "subject": "ad8fafdc04bcf1ce189173a204d0cce47af2d77d",
      "summary": "Historical materials archive: one confirmation, safe independent copies, recoverable operations and folder discovery",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed local-only Close of the completed task. Preserve implementation commits 608bce14,818c8edf,48f3a84d,297a2b01,ad8fafdc, task worktree and all validation evidence including original full-Python failure records and bounded replay results. No push, publication or packaging. --publish-close intentionally omitted; no cleanup or business-file operations.",
      "closed_at": "2026-11-16T11:01:49.274121Z"
    },
    {
      "task_id": "TASK_PYTHON_TEST_HARNESS_20261116",
      "tier": "standard",
      "subject": "0e41331a1ee695b6aa33ffcf85c379b89005d824",
      "summary": "Fix Python test path-budget failures and obsolete native folder picker mocks",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed local-only Close of the completed Python test harness task. Preserve implementation commits 1d59806c and 0e41331a, the task worktree, all RED/GREEN evidence, original full-run failure records, final affected replay and integration verification. No push, publication or packaging. --publish-close intentionally omitted; no cleanup, file moves or business-file operations.",
      "closed_at": "2026-11-16T11:51:02.837983Z"
    },
    {
      "task_id": "TASK_LEGACY_IMPORT_CLEANUP_20261116",
      "tier": "high_risk",
      "subject": "7457d4c56b2dcbbea98d906009e556ce14777332",
      "summary": "Back up and clear exactly nine approved legacy import copies plus one database-only remainder; recycle copies locally",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed local-only Close on 2026-11-17. Preserve implementation7457d4c, integration417e2b7b, task checkout, complete database/tree backups and all audit/validation/recycle evidence at D:/ConnLabCleanupBackups/20261116-235317-legacy-import-cleanup. No backup/worktree/recycle cleanup, no database or directory mutation, no push, publication or packaging. --publish-close intentionally omitted.",
      "closed_at": "2026-11-16T22:39:10.776852Z"
    },
    {
      "task_id": "TASK_RENAMED_IMPORT_CLEANUP_20261117",
      "tier": "high_risk",
      "subject": "c46be8246ca79efc2a67d3340f597f40fe14bab3",
      "summary": "Back up and unlink the single approved DL-2026-11-013 [56cdd25d] legacy copy, then recycle it locally",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed Close on 2026-11-17. Existing local-only authority persists: preserve implementation c46be824, integration f958e071, task checkout, full DB/tree backups and audit/validation/recycle evidence at D:/ConnLabCleanupBackups/20261117-070750-renamed-import-cleanup, including original strict check differences and User-confirmed MaterialsDev/rev2 configuration. Preserve previous cleanup backups/evidence too. No business-data/config changes, no backup/worktree/bin cleanup, no push/publication/packaging. --publish-close intentionally omitted.",
      "closed_at": "2026-11-16T23:20:12.858153Z"
    },
    {
      "task_id": "TASK_DEV_STORAGE_ISOLATION_20261117",
      "tier": "high_risk",
      "subject": "23a951501cf2d107177cd544a34ff27e9e52e768",
      "summary": "Lazy environment output defaults, runtime/browser data-instance isolation and bounded local development material migration with old copies retained",
      "disposition": "completed",
      "decision_ref": "User explicitly closes this completed task locally only. Preserve implementation commits, old directory copies, database backups, audit and validation evidence. No push, publication, packaging, or checkout reclamation.",
      "closed_at": "2026-11-17T10:33:15.512206Z"
    },
    {
      "task_id": "TASK_FOLDER_SYNC_RENAME_20261117",
      "tier": "high_risk",
      "subject": "6ecb3dbd73f3c132c29778df1cdbd6337acce6c3",
      "summary": "Fix public working copy confirmation/execution and preserve verified project child-folder description renames in development and release environments.",
      "disposition": "completed",
      "decision_ref": "User accepted all three directory rules and explicitly requested local Close on 2026-11-18. Stop only isolated acceptance services; retain local commits, branch/worktree, test database/files and validation records. Do not push or publish; --publish-close intentionally omitted. Services 5217/8837 stopped with ownership evidence in tmp/folder-root-acceptance-20261118-071621/services-stopped.json. No real business data mutation.",
      "closed_at": "2026-11-17T23:29:27.592510Z"
    },
    {
      "task_id": "TASK_LIBRARY_STATUS_HINTS_20261118",
      "tier": "standard",
      "subject": "5484492210ecb56262dec8c1288981e27bff2c82",
      "summary": "Finish compact material-library browsing, selected-file and explicit Workbench copy-target guidance; correct boundary documentation.",
      "disposition": "completed",
      "decision_ref": "User accepted and requested completed local Close. Verified only isolated acceptance services on 5238/8858 stopped. Preserve local commits, worktree, acceptance database, sample files and validation evidence. No push or publication; --publish-close intentionally omitted. No real business data operation.",
      "closed_at": "2026-11-17T23:58:15.759335Z"
    },
    {
      "task_id": "TASK_STEP_REPORT_EVIDENCE_20261118",
      "tier": "standard",
      "subject": "432255a19702962481c94a92a090dabf6a66d7ef",
      "summary": "Show current report evidence for the exact selected Matrix step in Workbench and open its read-only source detail in Report Workspace.",
      "disposition": "completed",
      "decision_ref": "User accepted the step report evidence feature and requested local close only; retain local commits, no push.",
      "closed_at": "2026-11-18T09:52:03.957237Z"
    },
    {
      "task_id": "TASK_TOOLS_WRENCH_ICON_20261118",
      "tier": "micro",
      "subject": "9842e14eaeef29405420517e4bf322bd67ed2333",
      "summary": "Use an outlined wrench for the Tools icon.",
      "disposition": "completed",
      "decision_ref": "User requested Close. Local task closure under the established no-push workflow.",
      "closed_at": "2026-11-18T10:17:03.342458Z"
    },
    {
      "task_id": "TASK_PROJECT_FOLDER_ACTIONS_20261119",
      "tier": "micro",
      "subject": "427807f12a89582d064fffa8ab7d4cf372cb3014",
      "summary": "Move the project-folder button out of the sidebar and onto the four project subpage headers.",
      "disposition": "completed",
      "decision_ref": "User asked to close the just-delivered project-folder action task. Local closure under the standing no-push workflow; preserve the separate encryption task and evidence.",
      "closed_at": "2026-11-19T11:10:42.083993Z"
    },
    {
      "task_id": "TASK_RETIRE_LEGACY_ENTRY_20261119",
      "tier": "micro",
      "subject": "bb22b161175517a760372929404a62fc7b837050",
      "summary": "Retire legacy folder linking and Continue Testing entry points",
      "disposition": "completed",
      "decision_ref": "User explicitly requested local-only closure of the two retired entry points, retaining implementation and verification evidence.",
      "closed_at": "2026-11-19T12:17:39.909041Z"
    },
    {
      "task_id": "TASK_LTR_OWNER_DISPLAY_20261119",
      "tier": "micro",
      "subject": "b87cdfc11b127b3c743ff2d73ea333f08fa8b761",
      "summary": "Display formal LTR numbers only for current owners and label transferred numbers in project details.",
      "disposition": "completed",
      "decision_ref": "User explicitly requested local-only close of the LTR duplicate display fix. Retain implementation b87cdfc1, validation evidence in 94b1f778, and the task worktree and test artifacts. No push, publication or packaging.",
      "closed_at": "2026-11-19T12:44:22.694152Z"
    },
    {
      "task_id": "TASK_ENCRYPTION_PICKER_20261118",
      "tier": "standard",
      "subject": "00b7ac2a8cca1211ea82dbf0085607b08bbe75ae",
      "summary": "Combine Tools encryption actions and use foreground Windows file/folder selection.",
      "disposition": "completed",
      "decision_ref": "User authorized local-only close after completed validation was verified. Final implementation 00b7ac2a and integration a7886919 are retained in master. Final validation record 64180b75 and initial validation record 91395a54, task worktree, logs, screenshots and isolated encryption evidence are retained. No push, publication or packaging.",
      "closed_at": "2026-11-19T12:46:02.406517Z"
    },
    {
      "task_id": "TASK_PORTABLE_OUTPUT_ROOT_TEST_20261119",
      "tier": "micro",
      "subject": "26fe46960c0d796bfbc7738859b4a9c8ecf1d2af",
      "summary": "Align portable project recovery tests with registered workspace and offline protection rules.",
      "disposition": "completed",
      "decision_ref": "User explicitly requested local-only close. Preserve implementation 26fe4696, the full regression board record 8b7570b8, task checkout and complete isolated validation evidence at D:/ConnLabDev/TestArtifacts/r1912307/verification.json. No push, publication or packaging.",
      "closed_at": "2026-11-19T14:57:26.609353Z"
    },
    {
      "task_id": "TASK_BROWSER_RELEASE_README_PATHS_20261120",
      "tier": "micro",
      "subject": "490d69faaa90fe0c3a7cf241e778b538fa29f409",
      "summary": "Correct browser release README storage paths and verify the rebuilt portable package locally.",
      "disposition": "completed",
      "decision_ref": "User explicitly requested local-only close. Preserve README fix 490d69fa, validation record c7bdd6db, rebuilt ConnLab_Web_202611200711_v0.1.0 in the task checkout, and isolated build and startup evidence at D:/ConnLabDev/TestArtifacts/release-readme-20261120/install-verification.json. No push, publication or artifact upload.",
      "closed_at": "2026-11-19T23:28:35.644141Z"
    },
    {
      "task_id": "TASK_EQUIPMENT_REVIEW_WORDING_20261123",
      "tier": "micro",
      "subject": "8806317aa3be27ca7fe259ef38b766783b4c7819",
      "summary": "Explain when equipment IDs are missing from the calibration workbook.",
      "disposition": "completed",
      "decision_ref": "User explicitly requested local-only close. Preserve implementation commit 8806317a and validation record 58fcf14d with 75 passing tests. No push, publication or packaging.",
      "closed_at": "2026-11-23T11:39:38.818328Z"
    },
    {
      "task_id": "TASK_EQUIPMENT_ID_FORMAT_HINT_20261123",
      "tier": "micro",
      "subject": "7f4092b31cfeb35fb5238377343a57c90a755c6f",
      "summary": "Show the standard equipment ID format in report update guidance.",
      "disposition": "completed",
      "decision_ref": "User explicitly requested local-only close. Preserve implementation commit 7f4092b3 and validation record a1206d41 with 75 passing tests. No push, publication or packaging.",
      "closed_at": "2026-11-23T11:46:42.773691Z"
    },
    {
      "task_id": "TASK_RELEASE_EQUIPMENT_UPDATE_20261123",
      "tier": "standard",
      "subject": "7ce090211d6ad3cfe2cedc9979fc7be868265171",
      "summary": "Fix release equipment update failures with long report paths and clarify calibration access failures.",
      "disposition": "completed",
      "decision_ref": "User explicitly requested final close. Preserve fixes acd001b2 and 7ce09021, the 212 Python and 80 frontend tests, and isolated release recovery evidence. Follow the ordinary fast-forward close gate.",
      "closed_at": "2026-11-23T13:29:56.257162Z"
    },
    {
      "task_id": "TASK_RELEASE_PROJECT_FOLDER_RELINK_20261123",
      "tier": "high_risk",
      "subject": "1fffea7308281c572b67fdb874fda0a8f11cd769",
      "summary": "Recover the local release folder binding for DL-2026-09-001.",
      "disposition": "completed",
      "decision_ref": "User explicitly requested final close. Preserve the local database and manifest backup and verified release status. The task only changed local project data and the board. Use the ordinary fast-forward close gate for the board.",
      "closed_at": "2026-11-23T14:50:50.112235Z"
    },
    {
      "task_id": "TASK_PROJECT_FOLDER_FOREGROUND_20261125",
      "tier": "micro",
      "subject": "fbce6d70ada2f5135112a25a735c227646ed1bf7",
      "summary": "Show the folder explicitly opened by the user in the foreground on Windows.",
      "disposition": "completed",
      "decision_ref": "User explicitly requested local close only. Retain implementation fbce6d70 and validation in finish commit 1462acd4, including 11 tests and isolated Windows Explorer foreground evidence.",
      "closed_at": "2026-11-24T22:44:33.166599Z"
    },
    {
      "task_id": "TASK_IR_DWV_TEMPLATE_DISCOVERY_20261124",
      "tier": "standard",
      "subject": "e53430faf72afcf0960b05eaee4f1fa6a7aa6a21",
      "summary": "Discover the IR/DWV template from Template folder when the form is requested.",
      "disposition": "completed",
      "decision_ref": "User explicitly requested local close only. Preserve implementation e53430fa and validation in finish commit 3f96ab70: 229 backend tests, 23 frontend tests, production build and approved workbook copy validation.",
      "closed_at": "2026-11-24T22:45:21.066677Z"
    },
    {
      "task_id": "TASK_LIBRARY_ENTRY_BACK_20261125",
      "tier": "micro",
      "subject": "df0bd22ef29cf17d14f94159c800b4fb10917a7d",
      "summary": "Separate library navigation from receipt picking and add contextual Back.",
      "disposition": "completed",
      "decision_ref": "User explicitly closed the completed library entry and Back navigation task. Local Edge click verification, frontend test results, fixture data and existing receipt verification records are retained.",
      "closed_at": "2026-11-24T23:59:22.262803Z"
    },
    {
      "task_id": "TASK_PROJECT_FOLDER_RESOLUTION_20261125",
      "tier": "high_risk",
      "subject": "eba0bda389a6c7ec80aee6a4905b2af04e01df6e",
      "summary": "Hide unavailable library locations and safely resolve missing registered project workspaces.",
      "disposition": "completed",
      "decision_ref": "User closed the accepted project folder resolution and library Back revision. Keep the implementation and isolated QA evidence locally.",
      "closed_at": "2026-11-25T14:18:51.652838Z"
    },
    {
      "task_id": "TASK_LIBRARY_MATERIAL_TREE_20261125",
      "tier": "standard",
      "subject": "cb2ff38f1c555b067439056c9e3b23feb2d686a1",
      "summary": "Expand project material folders inline in the reference library.",
      "disposition": "completed",
      "decision_ref": "User accepted the library task and asked to close it first. Retain implementation and verification locally.",
      "closed_at": "2026-11-25T22:33:03.364913Z"
    },
    {
      "task_id": "TASK_LIBRARY_PROJECT_TABLE_20261126",
      "tier": "standard",
      "subject": "e18656da17d59e2615a047901de8738d1eac3e1d",
      "summary": "Paginate project materials in a wider two-column registry table.",
      "disposition": "completed",
      "decision_ref": "User accepted and requested local close; retain implementation and verification evidence.",
      "closed_at": "2026-11-25T23:51:07.465433Z"
    },
    {
      "task_id": "TASK_LIBRARY_ID_WIDTH_20261126",
      "tier": "micro",
      "subject": "c7270bfc3147838a39ffd5a96bd9e2c979fe3475",
      "summary": "Halve the Project ID column in Project Library.",
      "disposition": "completed",
      "decision_ref": "User accepted the Project ID column width and requested the search clearing fix locally.",
      "closed_at": "2026-11-26T00:07:26.102359Z"
    },
    {
      "task_id": "TASK_LIBRARY_SEARCH_CLEAR_20261126",
      "tier": "micro",
      "subject": "b5987e71277b5bb5ae039a18da1c84b1e0d58934",
      "summary": "Update library results when the search box is cleared.",
      "disposition": "completed",
      "decision_ref": "User explicitly approved local close and customer report repair.",
      "closed_at": "2026-11-26T10:46:28.565922Z"
    },
    {
      "task_id": "TASK_CUSTOMER_REPORT_SECTION_REVIEW_20261126",
      "tier": "standard",
      "subject": "0447ef78b47746cf09cdcfbf83a8e2d2a77a9ad8",
      "summary": "Preserve customer-report headings and generate reviewable drafts for missing sections.",
      "disposition": "completed",
      "decision_ref": "User accepted customer report fixes and requested local-only closure, retaining commits, Word samples and evidence.",
      "closed_at": "2026-11-26T11:22:10.446645Z"
    },
    {
      "task_id": "TASK_LIBRARY_OPEN_FOLDER_COLOR_20261125",
      "tier": "micro",
      "subject": "d8f1e51ab402f1a564488ffa82a58b827a8e875c",
      "summary": "Match the library Open folder button background to Back.",
      "disposition": "completed",
      "decision_ref": "User requested local-only close after verification. Edge colors.json and local master implementation d8f1e51a verified.",
      "closed_at": "2026-11-26T12:06:39.359155Z"
    },
    {
      "task_id": "TASK_LIBRARY_MAX_PATH_20261126",
      "tier": "standard",
      "subject": "0c0c973fa21e7c49b063c312b8714e9387100a0d",
      "summary": "Handle Windows long material paths in library discovery, access and archival receipt",
      "disposition": "completed",
      "decision_ref": "User accepted the verified materials long-path repair and requested closure.",
      "closed_at": "2026-11-26T15:44:07.683527Z"
    },
    {
      "task_id": "TASK_LIBRARY_OPEN_FOLDER_RIGHT_20261126",
      "tier": "micro",
      "subject": "6f35e5d175e1c75dd41f3ca73d939ac6e0ea24cb",
      "summary": "Align the reference library Open folder button at the right end of the path row",
      "disposition": "completed",
      "decision_ref": "User explicitly requested local close only. Retain the integrated implementation and validation evidence.",
      "closed_at": "2026-11-26T16:04:26.424727Z"
    },
    {
      "task_id": "TASK_DEV_LIBRARY_DEFAULT_20261127",
      "tier": "micro",
      "subject": "5c15eaf41c72fc73bdbf1a2317da8eb1db1ccfad",
      "summary": "Use Library as the development materials directory name",
      "disposition": "completed",
      "decision_ref": "User accepted and requested local closure only. Preserve commits and validation records. No push or release.",
      "closed_at": "2026-11-27T22:16:14.333822Z"
    },
    {
      "task_id": "TASK_BROWSER_TEMPLATE_BUNDLE_20261128",
      "tier": "micro",
      "subject": "c007b72217cb21a0d2307dead6d24ac2779d496e",
      "summary": "Stage the six approved generation templates and empty project layout for portable browser packaging",
      "disposition": "completed",
      "decision_ref": "User accepted template packaging and authorized local close only. Keep report task. No publication.",
      "closed_at": "2026-11-27T23:27:52.300754Z"
    },
    {
      "task_id": "TASK_REPORT_CONTENT_ENTRY_20261127",
      "tier": "standard",
      "subject": "84f67fa360aedc01e18a8661f851d2a9a84f9439",
      "summary": "Simplify report entry, section editing and direct customer copies",
      "disposition": "completed",
      "decision_ref": "User accepted the report workspace optimization for local closure only. Preserve implementation, isolated Word and Excel samples, screenshots and acceptance records. No push, release or packaging.",
      "closed_at": "2026-11-28T00:05:56.281043Z"
    },
    {
      "task_id": "TASK_CUSTOMER_REPORT_ONE_CLICK_20261128",
      "tier": "standard",
      "subject": "6aa9dc80d44c509f0c2866a25b94dfd786a4a389",
      "summary": "Generate independent customer Word reports in one click with source-bound exceptions",
      "disposition": "completed",
      "decision_ref": "User explicitly authorized local close and retention of the report work, then registration of the intake fix. Local only.",
      "closed_at": "2026-11-28T02:42:33.296005Z"
    },
    {
      "task_id": "TASK_INTAKE_EMAIL_FORM_20261128",
      "tier": "standard",
      "subject": "937ea4e8fd249fd3cb21f7db5f330600017d4ac1",
      "summary": "Recognize the first laboratory request in an email and compare its form revision with the configured E-3718 template",
      "disposition": "completed",
      "decision_ref": "User explicitly authorized local closure of the email request auto-detection and E-3718 template revision task. Retain implementation and isolated verification, no publication.",
      "closed_at": "2026-11-28T03:08:13.034812Z"
    },
    {
      "task_id": "TASK_INTAKE_REQUIRED_ACTIONS_20261128",
      "tier": "standard",
      "subject": "b7b1736c9d71082a51ff7bd749c039921e26dba0",
      "summary": "Show actionable missing fields before applying an LTR number",
      "disposition": "completed",
      "decision_ref": "User accepted intake required-field actions and requested local closure only, 2026-11-28",
      "closed_at": "2026-11-28T03:21:44.583020Z"
    },
    {
      "task_id": "TASK_MANAGED_FOLDER_DOCS_20261128",
      "tier": "micro",
      "subject": "6621b166e8c5cd41380e3d40d74c8445b2d36178",
      "summary": "Correct the managed folder descriptions in the browser operator and development migration guides",
      "disposition": "completed",
      "decision_ref": "User approved local-only closure of Settings managed folder documentation task; retain document commit and validation records.",
      "closed_at": "2026-11-28T03:48:06.711796Z"
    },
    {
      "task_id": "TASK_PROJECT_FILE_GUIDANCE_20261128",
      "tier": "standard",
      "subject": "dd02cab9286001c3027ffe2704e48476868acf86",
      "summary": "Explain project file readiness and verify Application Form lab fields",
      "disposition": "completed",
      "decision_ref": "User accepted local close of project file guidance and application form write-back. Retain implementation dd02cab9, Word samples, screenshots at 874 and 390 px, and verification records in retained_archives/project-file-guidance-20261128. Local only.",
      "closed_at": "2026-11-29T11:59:36.941615Z"
    },
    {
      "task_id": "TASK_BASIC_INFO_RESULTS_FORMAT_20261129",
      "tier": "micro",
      "subject": "816686b848a140efeb2f615d57d2b1a25a4f5d3e",
      "summary": "Place the request results format beside sample disposition and narrow the copy recipients field",
      "disposition": "completed",
      "decision_ref": "User accepted Results Format and field layout adjustments and requested a local-only close. Retain both implementation commits, screenshots and isolated validation records.",
      "closed_at": "2026-11-29T13:42:24.808230Z"
    },
    {
      "task_id": "TASK_PUBLIC_DIRECTORY_SYNC_20261129",
      "tier": "high_risk",
      "subject": "51cc91b6f804920643d134a70dc79670ad050ed4",
      "summary": "Manually sync new project files and back up confirmed local-only updates",
      "disposition": "completed",
      "decision_ref": "User accepted public directory sync and Workbench folder browsing; close this task locally only. Retain implementation commits, 625/1280 screenshots and isolated acceptance evidence.",
      "closed_at": "2026-11-30T07:06:58.368538Z"
    },
    {
      "task_id": "TASK_PROJECT_FOLDER_OPEN_ALIGNMENT_20261130",
      "tier": "micro",
      "subject": "e9c47e5f349940998ee5e5a4aa319968349d2bbe",
      "summary": "Align the Project folder open button with the Workbench folder shortcuts",
      "disposition": "completed",
      "decision_ref": "User accepts the Project folder button alignment and explicitly requested local close before correcting network public directory names.",
      "closed_at": "2026-11-30T10:31:06.642748Z"
    },
    {
      "task_id": "TASK_NETWORK_PUBLIC_FOLDER_LAYOUT_20261130",
      "tier": "high_risk",
      "subject": "bb5ec5584734752fc6b3ccadb99b4478ff4a0ea6",
      "summary": "Use the actual Open projects and Closed Projects folders on the laboratory public share",
      "disposition": "completed",
      "decision_ref": "User accepted the laboratory public directory layout fix and requested final Close. Retain verified implementation and isolated acceptance evidence.",
      "closed_at": "2026-11-30T10:53:41.267103Z"
    },
    {
      "task_id": "TASK_APPLICATION_FORM_FIELD_CORRECTIONS_20261130",
      "tier": "high_risk",
      "subject": "d2d02d3700da5a697f3a3dc3bfc4e70755c834e3",
      "summary": "Correct request form recipients, assigned personnel and estimated date",
      "disposition": "completed",
      "decision_ref": "User accepted application form recipient and lab field repairs and requested local close only, 2026-11-30",
      "closed_at": "2026-11-30T11:25:05.780751Z"
    },
    {
      "task_id": "TASK_INTERNAL_REPORT_REQUESTOR_EMAIL_20261129",
      "tier": "micro",
      "subject": "9778290e898b05eb81b0895151996cbaf76e095f",
      "summary": "Use the confirmed requestor email in the internal Word report header",
      "disposition": "completed",
      "decision_ref": "User requested local close of verified internal report REQUESTOR email task only, 2026-11-30",
      "closed_at": "2026-11-30T11:38:34.454290Z"
    },
    {
      "task_id": "TASK_GENERATE_FILES_PREVIEW_20261130",
      "tier": "standard",
      "subject": "4ce31f7ea68fbe5a0710d58a214e8bd057eaff76",
      "summary": "Check project files before opening the selection dialog",
      "disposition": "completed",
      "decision_ref": "user-20261201-local-close-generate-files",
      "closed_at": "2026-11-30T22:50:13.106091Z"
    },
    {
      "task_id": "TASK_MANAGED_PROJECT_FILE_TEMPLATES_20261201",
      "tier": "standard",
      "subject": "b6a3f5f7146548ea91bb9ffa8d31e525b23fef64",
      "summary": "Use the registered managed Template folder for project document and workbook generation",
      "disposition": "completed",
      "decision_ref": "User approved local template task closure and Explorer foreground repair without publication.",
      "closed_at": "2026-12-01T05:04:09.569767Z"
    },
    {
      "task_id": "TASK_EXPLORER_FOREGROUND_20261201",
      "tier": "standard",
      "subject": "23ac8463c9510aed355efc8165b8843df17d2b78",
      "summary": "Bring the requested Windows Explorer folder to the foreground",
      "disposition": "completed",
      "decision_ref": "User explicitly authorized local-only close of Explorer foreground and implementation of the Source Book encryption workflow.",
      "closed_at": "2026-12-01T11:39:52.032598Z"
    },
    {
      "task_id": "TASK_WORKBENCH_ENCRYPT_SOURCE_20261201",
      "tier": "high_risk",
      "subject": "9edbc126912eeedbbe18ede85df9c79540d9b393",
      "summary": "Encrypt workbench files with verified local Source Book originals and one-click default conflict skipping",
      "disposition": "completed",
      "decision_ref": "User confirmed closing the validated Workbench encryption task. Retain the local implementation and acceptance evidence.",
      "closed_at": "2026-12-01T12:12:11.971682Z"
    },
    {
      "task_id": "TASK_BASIC_REVIEW_ENTRY_20261201",
      "tier": "standard",
      "subject": "4f772e489d8c8386fd73288dfdd1c22197da8b36",
      "summary": "Move Basic Information source review to a contextual Workbench reminder and focus the changed field",
      "disposition": "completed",
      "decision_ref": "User accepted and requested closure of the Basic Information review entry task. Retain implementation and local acceptance evidence.",
      "closed_at": "2026-12-01T14:09:39.253102Z"
    },
    {
      "task_id": "TASK_PUBLIC_SYNC_SPEED_20261201",
      "tier": "high_risk",
      "subject": "1777859639a2fe73d8b81d1e8dad5222e9797f7b",
      "summary": "Reduce public working copy synchronization time on shared drives",
      "disposition": "completed",
      "decision_ref": "User accepted the public synchronization optimization and conflict dialog and requested local closure only, retaining implementation and evidence.",
      "closed_at": "2026-12-01T16:09:04.645588Z"
    },
    {
      "task_id": "TASK_GENERATE_FILES_LAYOUT_20261201",
      "tier": "micro",
      "subject": "c18d8acd3ca0c870c1e0d57427105f6f933d31d0",
      "summary": "Widen the project files dialog and keep its actions visible",
      "disposition": "completed",
      "decision_ref": "User authorized closing the verified Generate project files dialog layout task locally only, retaining the implementation, responsive screenshots, and isolated acceptance evidence.",
      "closed_at": "2026-12-01T16:12:26.358376Z"
    },
    {
      "task_id": "TASK_RELEASE_UI_REGRESSIONS_20261202",
      "tier": "standard",
      "subject": "b41b6f396ef86ed599d88384d829bf7466e77d95",
      "summary": "Keep public sync conflict keyboard focus and make project file generation reachable at narrow widths",
      "disposition": "completed",
      "decision_ref": "User confirmed final Close of the verified Workbench narrow header and partial public sync dialog focus task.",
      "closed_at": "2026-12-01T22:47:29.026829Z"
    },
    {
      "task_id": "TASK_SIDEBAR_LIBRARY_LABEL_20261202",
      "tier": "micro",
      "subject": "89bfcb90373d4fae2968c9d39d8994031e0f3df4",
      "summary": "Shorten the sidebar label to Library",
      "disposition": "completed",
      "decision_ref": "User confirmed closing the verified sidebar Library label task.",
      "closed_at": "2026-12-01T23:01:33.512985Z"
    },
    {
      "task_id": "TASK_PROJECT_FILES_ROW_GUIDANCE_20261202",
      "tier": "micro",
      "subject": "5c5fe4b2bfa1521e1c2c1663d0ab4a735052d5f7",
      "summary": "Move file generation help into blocked rows",
      "disposition": "completed",
      "decision_ref": "User authorized local-only closure and retention of the verified implementation and isolated wide and narrow screenshots.",
      "closed_at": "2026-12-01T23:15:35.604060Z"
    },
    {
      "task_id": "TASK_PROJECT_FILES_CHECKBOX_REPLACEMENT_20261202",
      "tier": "micro",
      "subject": "5f85f3fa3579b5fbe0abb70ad6edc8066b397eb4",
      "summary": "Select existing project files for backup and replacement by checkbox",
      "disposition": "completed",
      "decision_ref": "User requested local-only closure of the project files checkbox replacement task, retaining the implementation and isolated wide and narrow acceptance evidence.",
      "closed_at": "2026-12-01T23:34:40.038006Z"
    },
    {
      "task_id": "TASK_PROJECT_FILES_HIDE_EXISTING_20261202",
      "tier": "micro",
      "subject": "0bf117ebbabbda287231b3ddada3c62ce337b997",
      "summary": "Hide the routine existing-file status in the project files dialog",
      "disposition": "completed",
      "decision_ref": "User requested local-only closure of the Existing file status row task, retaining the implementation and isolated wide and narrow acceptance evidence.",
      "closed_at": "2026-12-01T23:45:38.170296Z"
    },
    {
      "task_id": "TASK_WORKBENCH_ENCRYPT_LOCK_20261202",
      "tier": "micro",
      "subject": "48224b4f5841c2663d9cc7d23adf81c21a536441",
      "summary": "Replace the Workbench Encrypt files control with a lock button",
      "disposition": "completed",
      "decision_ref": "User requested local-only closure after rechecking the lock-button implementation, 116 tests, and isolated UI verification at both widths. Retain the implementation, screenshots, and acceptance records.",
      "closed_at": "2026-12-01T23:49:04.775005Z"
    },
    {
      "task_id": "TASK_APPLICATION_FORM_FAILURES_ONLY_20261202",
      "tier": "standard",
      "subject": "2e78b22cf7620db3664362310dbe7bb9247285ad",
      "summary": "Show actionable failed Application Form fields only",
      "disposition": "completed",
      "decision_ref": "User confirmed closure. Retain the implementation and isolated acceptance evidence locally without publication.",
      "closed_at": "2026-12-02T05:02:08.658311Z"
    },
    {
      "task_id": "TASK_GLOBAL_SHELL_FOREGROUND_20261202",
      "tier": "standard",
      "subject": "688aaeb388415606ed1d6ff118ecf0a998ea5160",
      "summary": "Foreground the actual target of user local Windows open actions",
      "disposition": "completed",
      "decision_ref": "User confirmed closing the global Windows foreground task. Keep implementation and isolated acceptance evidence locally.",
      "closed_at": "2026-12-02T07:23:23.193481Z"
    },
    {
      "task_id": "TASK_PROJECT_FILE_BACKUP_TIMESTAMPS_20261202",
      "tier": "high_risk",
      "subject": "c1cb761a9dfa6fea0455b91fd6d28cadd2bfe084",
      "summary": "Use timestamped file backup batches and a single Open backup action",
      "disposition": "completed",
      "decision_ref": "User explicitly authorized local-only completion of the previous backup task and continuation of the LTR folder task.",
      "closed_at": "2026-12-02T13:10:37.503387Z"
    },
    {
      "task_id": "TASK_AUTO_PROJECT_FOLDER_LTR_20261202",
      "tier": "high_risk",
      "subject": "f5ae043dbed8287bf39f54bd241a5f3af4e136c9",
      "summary": "Prepare the local project folder once after New Project LTR registration",
      "disposition": "completed",
      "decision_ref": "用户确认关闭 LTR 项目文件夹任务",
      "closed_at": "2026-12-02T22:24:36.761735Z"
    },
    {
      "task_id": "TASK_REPORT_WORKSPACE_REFACTOR_20261203",
      "tier": "standard",
      "subject": "791b2fa84d084728bd5807c489fa016edd3c2525",
      "summary": "Complete the accepted ConnLab report workspace refactor and 0. Header editing flow",
      "disposition": "completed",
      "decision_ref": "用户已确认关闭 TASK_REPORT_WORKSPACE_REFACTOR_20261203；保留报告工作台重构与 0. Header 的 104 个产品改动，提交并推送到 GitHub master。",
      "closed_at": "2026-12-03T00:43:29.944681Z"
    },
    {
      "task_id": "TASK_REPORT_STARTUP_20261203",
      "tier": "high_risk",
      "subject": "c25fa31df5dd1cab29349360eae67fc310059a99",
      "summary": "Start, reuse and update reviewed Word working reports throughout the project",
      "disposition": "completed",
      "decision_ref": "用户同意按顺序全部执行，包括第3章验收通过后关闭并推送。已核对真实 Word、浏览器、回归与独立复审记录。",
      "closed_at": "2026-12-03T11:07:20.970625Z"
    },
    {
      "task_id": "TASK_REPORT_CONSISTENCY_20261203",
      "tier": "high_risk",
      "subject": "fe7d46d079da20a7eac8d9ac045244816b6c11ae",
      "summary": "Review Matrix chapters 4 and 5, reconcile Group and Step evidence in chapter 6 and check report consistency before delivery",
      "disposition": "completed",
      "decision_ref": "用户在本对话明确要求关闭任务",
      "closed_at": "2026-12-06T00:51:07.369686Z"
    },
    {
      "task_id": "TASK_REPORT_RELEASE_ENTRY_20261206",
      "tier": "standard",
      "subject": "a1f60491b1a46ec25700e94e5a4dd01309207716",
      "summary": "Separate customer report generation, release review and internal chapter checks",
      "disposition": "completed",
      "decision_ref": "用户在本对话明确要求关闭任务",
      "closed_at": "2026-12-06T02:00:01.337340Z"
    },
    {
      "task_id": "TASK_REPORT_HEADER_SOURCES_20261206",
      "tier": "high_risk",
      "subject": "e368f42c5344fed2864ed5a9b2a1a0864aba967d",
      "summary": "Edit report header by authority, actual dates and laboratory roles",
      "disposition": "completed",
      "decision_ref": "用户明确回复本机关闭页眉任务，不推送",
      "closed_at": "2026-12-07T10:31:02.667976Z"
    },
    {
      "task_id": "TASK_REPORT_EQUIPMENT_EDITOR_20261207",
      "tier": "high_risk",
      "subject": "28f7f2671386783c6981180846d38273b7a94f2b",
      "summary": "Edit Chapter 7 equipment IDs and refresh the Word equipment list",
      "disposition": "completed",
      "decision_ref": "用户明确批准补登记 13 个路径、合入并关闭第 7 章",
      "closed_at": "2026-12-08T03:09:28.280855Z"
    },
    {
      "task_id": "TASK_CUSTOMER_REPORT_HEADERS_20261208",
      "tier": "micro",
      "subject": "a7b53d3406b4767671d14ab370a8baf62a9081ab",
      "summary": "Fill independent customer-report first-page headers",
      "disposition": "completed",
      "decision_ref": "用户明确要求一起关闭客户报告页眉修复",
      "closed_at": "2026-12-08T03:21:00.148411Z"
    },
    {
      "task_id": "TASK_REPORT_HEADER_PROJECT_DEFAULTS_20261208",
      "tier": "standard",
      "subject": "1ff7d5647d3adf71254022eab5397684ea4683c2",
      "summary": "Save project report header edits independently from initial defaults",
      "disposition": "completed",
      "decision_ref": "User confirmed closure of the completed shared report header task.",
      "closed_at": "2026-12-08T14:03:43.596434Z"
    },
    {
      "task_id": "TASK_TOOLS_CUSTOMER_REPORT_CONVERSION_20261208",
      "tier": "standard",
      "subject": "68daf06da1a078650a15194c8f165a8a5ad9adf3",
      "summary": "Verify Internal Reports before Tools conversion, simplify sample review, and deliver checked customer copies",
      "disposition": "completed",
      "decision_ref": "User accepted the customer-report conversion optimization and explicitly requested final Close.",
      "closed_at": "2026-12-09T05:02:49.418668Z"
    },
    {
      "task_id": "TASK_TOOLS_CUSTOMER_REPORT_SINGLE_DECRYPT_20261209",
      "tier": "standard",
      "subject": "7e7b474c8f5bfb0e058552b0d614f99610d10ad1",
      "summary": "Reuse a bounded, short-lived protected report snapshot during Tools customer conversion.",
      "disposition": "completed",
      "decision_ref": "User explicitly requested final Close of the verified single-decryption optimization.",
      "closed_at": "2026-12-09T09:36:53.335667Z"
    },
    {
      "task_id": "TASK_TOOLS_CUSTOMER_REPORT_RESULT_LINK_20261209",
      "tier": "micro",
      "subject": "28cef9eb5e37c94d71c43782530e5828b0813651",
      "summary": "Open a newly saved customer report directly from its displayed path.",
      "disposition": "completed",
      "decision_ref": "User accepted and explicitly closed the project workspace customer-report conversion confirmation task.",
      "closed_at": "2026-12-10T09:47:07.101214Z"
    },
    {
      "task_id": "TASK_PROJECT_CUSTOMER_QUICK_ACTIONS_20261211",
      "tier": "micro",
      "subject": "35ce5bca0d6e64eaa9fdfd3c6df37a95bf07531d",
      "summary": "Keep generated customer reports accessible in the project report editor",
      "disposition": "completed",
      "decision_ref": "2026-12-11: User explicitly closed the customer report task after 11-004 rename, Word open and Check verification.",
      "closed_at": "2026-12-10T23:48:58.326307Z"
    },
    {
      "task_id": "TASK_REAL_REPORT_ELECTRICAL_EVIDENCE_20261210",
      "tier": "standard",
      "subject": "d6829815e6642ef9c476cdc29cf1d4a63acddfa6",
      "summary": "Recognize explicit shared electrical test conditions in real report workbooks",
      "disposition": "completed",
      "decision_ref": "2026-12-11: User explicitly closed the 013 electrical-integration task and requested Chapter 8 report revision development.",
      "closed_at": "2026-12-11T00:06:32.383591Z"
    },
    {
      "task_id": "TASK_REPORT_REVISION_RECORD_20261211",
      "tier": "high_risk",
      "subject": "107be786fe441fe6d3bc595e55c640b15d9256c1",
      "summary": "Create a new project report revision from Chapter 8 and inherit the revision in the customer copy",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed local closure of Chapter 8 and continuation with Chapter 4 and 5, without remote publication.",
      "closed_at": "2026-12-12T01:51:27.844470Z"
    },
    {
      "task_id": "TASK_REPORT_CHAPTER_MATRIX_20261212",
      "tier": "standard",
      "subject": "4ba4754b0cc7df43b5406e59b5d4e657bdf9e468",
      "summary": "Compare historical Chapter 4 sequence tables and identify Chapter 6 rows affected by method changes",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed local close and requested the remaining chapters in order; no remote publication.",
      "closed_at": "2026-12-12T02:54:14.962109Z"
    },
    {
      "task_id": "TASK_REPORT_METHOD_TABLE_HEADER_20261212",
      "tier": "micro",
      "subject": "75786105a105f589d740d15ca44a32aad378459c",
      "summary": "Recognize the 07-013 legacy Chapter 5 method table header",
      "disposition": "completed",
      "decision_ref": "User accepted the 07-013 Chapter 5 method table header fix and explicitly requested local closure followed by the documentation task. No publication.",
      "closed_at": "2026-12-12T05:09:52.495880Z"
    },
    {
      "task_id": "TASK_CODEX_GUIDANCE_20261212",
      "tier": "micro",
      "subject": "0a06c65c1f27b8f0d08b9c9d3fc74b46b5e31442",
      "summary": "Align ConnLab's Codex instructions and prompt examples with official OpenAI guidance",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed final Close for the current documentation task only.",
      "closed_at": "2026-12-12T05:41:48.656476Z"
    },
    {
      "task_id": "TASK_REPORT_CHAPTERS_6231_20261212",
      "tier": "standard",
      "subject": "815f1155808ff24c56c1e49f08db9443582cbeec",
      "summary": "Complete report chapter workflows in the agreed order 6, 2, 3, 1",
      "disposition": "completed",
      "decision_ref": "User accepted the chapters 6, 2, 3, 1 work and explicitly requested closing and publishing all 63 pending commits together with this close to origin/master.",
      "closed_at": "2026-12-12T05:50:42.432395Z"
    },
    {
      "task_id": "TASK_REPORT_EDITOR_FONT_20261212",
      "tier": "micro",
      "subject": "3df8ea1336b6ef6c5545eca230acb2b6faccda1a",
      "summary": "Unify report workspace editing controls with the ConnLab interface typeface",
      "disposition": "completed",
      "decision_ref": "User accepted the report workspace editor font unification and explicitly requested closing this task.",
      "closed_at": "2026-12-12T12:52:45.185880Z"
    },
    {
      "task_id": "TASK_CUSTOMER_TEMPERATURE_20261212",
      "tier": "standard",
      "subject": "0ca1b958e3bab8aaed83a8d6082226af6e9b8fc8",
      "summary": "Preserve approved temperature tables and curves in Tools and project customer reports",
      "disposition": "completed",
      "decision_ref": "User explicitly requested closure of the sole remaining task after reviewing its pending status, customer report temperature table and curve preservation.",
      "closed_at": "2026-12-12T23:54:41.414439Z"
    },
    {
      "task_id": "TASK_SAMPLE_DESCRIPTION_20261213",
      "tier": "standard",
      "subject": "26db34ad7c4af3b39dca2f1b427c9858189c45e8",
      "summary": "Automate Chapter 3 sample descriptions from project facts, preserve existing Word edits and verify sample photographs and customer copies",
      "disposition": "completed",
      "decision_ref": "2026-12-13 user confirmation 关闭任务 after Chapter 3 local delivery 26db34ad",
      "closed_at": "2026-12-13T01:22:45.177651Z"
    },
    {
      "task_id": "TASK_UI_FOUNDATION_20261213",
      "tier": "standard",
      "subject": "b0cc604bd7ee02e9cfb47da697963a75282eb89f",
      "summary": "ConnLab UI 统一设计与性能优化第一阶段",
      "disposition": "completed",
      "decision_ref": "User accepted Phase 1 on 2026-12-13. Local closure only. Proceed with Report UI.",
      "closed_at": "2026-12-13T02:06:30.342920Z"
    },
    {
      "task_id": "TASK_UI_REPORT_20261213",
      "tier": "standard",
      "subject": "f3da902a9bb93e06cb827e8a6c88e4b2a51e5afa",
      "summary": "ConnLab UI 第二阶段 Report 工作区设计与性能优化",
      "disposition": "completed",
      "decision_ref": "用户确认关闭第二阶段任务，含标题调整版 f3da902a",
      "closed_at": "2026-12-13T03:36:00.477264Z"
    },
    {
      "task_id": "TASK_CH3_EDITOR_20261213",
      "tier": "high_risk",
      "subject": "c8d1a52de7848edd6cde25d2dc6eb5edcaab24b9",
      "summary": "Chapter 3 sample editing, grouping and native Word round trip",
      "disposition": "completed",
      "decision_ref": "User confirmed closure 2026-12-13: 关闭任务",
      "closed_at": "2026-12-13T05:04:58.733066Z"
    },
    {
      "task_id": "TASK_SAMPLE_SHEET_20261213",
      "tier": "standard",
      "subject": "8d35972d2e2a43acd5fcc98eb03fcb50b302ec50",
      "summary": "Streamline Chapter 3 sample sheet actions and inline receipt dates",
      "disposition": "completed",
      "decision_ref": "User confirmed 关闭任务 for TASK_SAMPLE_SHEET_20261213 after local delivery in thread 01a268d3-5adb-79e3-a7fa-673517d57014",
      "closed_at": "2026-12-13T06:25:20.311096Z"
    },
    {
      "task_id": "TASK_UI_3A_STEP_SEMANTICS_AND_REPORT_SAFETY",
      "tier": "high_risk",
      "subject": "f2d7754e745cb761dc3ca61a8669e7ce59316006",
      "summary": "Unify Matrix step semantics and safeguard report generation, evidence and verdicts (UI phase 3A)",
      "disposition": "completed",
      "decision_ref": "用户确认关闭3A任务，按此前要求仅本地关闭，不推送。",
      "closed_at": "2026-12-13T14:42:12.107337Z"
    },
    {
      "task_id": "TASK_REPORT_WORDING_20261213",
      "tier": "high_risk",
      "subject": "794a92fdafff6d8f66324146d18b9d887d791500",
      "summary": "Report Purpose and Conclusions: single editor, reusable wording, first Word generation with current evidence, folder import and versions",
      "disposition": "completed",
      "decision_ref": "用户确认：好的，当前任务可以关闭了",
      "closed_at": "2026-12-15T02:20:50.304369Z"
    },
    {
      "task_id": "TASK_REPORT_CONCLUSIONS_20261215",
      "tier": "high_risk",
      "subject": "459c17b9a38d9c655d2d7ea1c2a0715164d08e37",
      "summary": "Conclusions: reusable independent chapter templates, editable drafts and release-time review",
      "disposition": "completed",
      "decision_ref": "用户确认第 2 章 Conclusions 优化验收通过并正式关闭，释放主任务名额。保留 07-115 隔离材料及五项后续事项，未批准业务报告放行。",
      "closed_at": "2026-12-15T05:36:13.588457Z"
    },
    {
      "task_id": "TASK_UI_3B_MATRIX_STEP_DEFINITION",
      "tier": "high_risk",
      "subject": "b4afdf6123a9faffeddfd07d23cba75af3db0e90",
      "summary": "Matrix Editor unified UI, step definitions, read-only output previews and revision impact",
      "disposition": "completed",
      "decision_ref": "用户确认 3B Matrix Editor 统一设计、测试步骤定义优化及补充修复均已通过独立验收，正式批准仅本地关闭。不推送，不启动后续任务。",
      "closed_at": "2026-12-15T08:10:39.751301Z"
    },
    {
      "task_id": "TASK_REPORT_TABLES_20261215",
      "tier": "high_risk",
      "subject": "e1847daeb4255ee56e4f124db78407eed1b89bff",
      "summary": "Report Chapters 4 and 5: approved compact Matrix and method tables, Word fidelity, linked notes, images and one save",
      "disposition": "completed",
      "decision_ref": "用户确认第4、5章最后一轮优化验收通过，正式关闭并释放主任务名额。保留真实项目回归材料，不启动其他任务。远端同步按用户要求另行通过发布检查。",
      "closed_at": "2026-12-15T13:03:26.448712Z"
    },
    {
      "task_id": "TASK_UI_3C1_RESULTS_WORKSHEET_NAVIGATION",
      "tier": "high_risk",
      "subject": "3e452c5b2e0f14cae81a9a95a25016f584134146",
      "summary": "3C-1 Read-only six-column Chapter 6 worksheet with exact Workbench navigation and restoration",
      "disposition": "completed",
      "decision_ref": "用户确认 3C-1 补充修复验收通过，关闭并接续 3C-2，完成后等待验收。",
      "closed_at": "2026-12-15T14:41:35.659118Z"
    },
    {
      "task_id": "TASK_UI_3C2_RESULTS_WORKSHEET_EDITING",
      "tier": "high_risk",
      "subject": "28a93a774cc6e7b6c30f9b415ede14c0f89b784c",
      "summary": "3C-2 Shared Chapter 6 results worksheet, recoverable drafts and qualitative confirmation",
      "disposition": "completed",
      "decision_ref": "用户已验收 3C-2，明确授权本地 CloseAndSubmit 接续 3C-2B，不推送。",
      "closed_at": "2026-12-16T00:15:51.040567Z"
    },
    {
      "task_id": "TASK_UI_3C2B_QUALITATIVE_RESULTS",
      "tier": "high_risk",
      "subject": "9de6866fef2653b9f98af04b422a1de1b9d42bde",
      "summary": "3C-2B 第6章普通定性结果快速填写、集中确认与保存性能优化",
      "disposition": "completed",
      "decision_ref": "User accepted 3C-2B including final duration protection and requests local close and independent main 3C-3, no push",
      "closed_at": "2026-12-16T03:35:20.557480Z"
    },
    {
      "task_id": "TASK_UI_3C3_WORKBENCH_OVERVIEW_NAVIGATION",
      "tier": "high_risk",
      "subject": "7933941af4225d49a00a92c60d010c8bc8aba1a5",
      "summary": "3C-3 Workbench 全宽项目进度总览与导航性能优化",
      "disposition": "completed",
      "decision_ref": "用户请求验收闭3C-3。已复核集成版本 7933941a、180 轮原始性能记录、进度与导航保护。验收通过，沿用本任务不推送的范围，仅本地关闭 3C-3。",
      "closed_at": "2026-12-16T05:04:27.222135Z"
    },
    {
      "task_id": "TASK_TOOLS_LIST_20261216",
      "tier": "micro",
      "subject": "3e44122aeb6eb17f760c20363961fc24fd28e8f0",
      "summary": "Standalone Tools grouped action rows and inline review feedback",
      "disposition": "completed",
      "decision_ref": "User confirmed Tools closure, publication deferred by approval review",
      "closed_at": "2026-12-16T07:08:53.214658Z"
    },
    {
      "task_id": "TASK_UI_3D1A_UNIFIED_MEASUREMENT_IMPORT",
      "tier": "high_risk",
      "subject": "2d11536204a0131b1fcb081e6ee5530f1d960a74",
      "summary": "3D-1A 第6章统一导入基础及 IR/DWV 核对与集中确认",
      "disposition": "completed",
      "decision_ref": "User explicitly accepted the final 3D-1A revision after independent verification and approved local closure only. No remote push.",
      "closed_at": "2026-12-16T10:54:39.173926Z"
    },
    {
      "task_id": "TASK_SETTINGS_LIST_20261216",
      "tier": "high_risk",
      "subject": "bb249d2eb7f6a0c2f924945ba08913f7038c6c38",
      "summary": "Settings grouped paths, per-row drafts and checked save",
      "disposition": "completed",
      "decision_ref": "User accepted Settings and LTR identification and explicitly requested formal closure per project workflow",
      "closed_at": "2026-12-16T11:43:03.432712Z"
    },
    {
      "task_id": "TASK_UI_3D1B_LLCR_CR_MEASUREMENT_IMPORT",
      "tier": "high_risk",
      "subject": "bcb0789ec0482377b47cebb8fe352200d7e2909e",
      "summary": "3D-1B 第6章 LLCR、CR 专业测量统一导入、多阶段计算、统计核对及报告预览",
      "disposition": "completed",
      "decision_ref": "User explicitly accepted final 3D-1B and authorized local CloseAndSubmit to 3D-1C on 2026-12-17",
      "closed_at": "2026-12-17T07:21:05.427374Z"
    },
    {
      "task_id": "TASK_UI_3D1C_MECHANICAL_FORCE_MEASUREMENT_IMPORT",
      "tier": "high_risk",
      "subject": "392c83c00a571e5f27e8bcfba42d70eadf67300d",
      "summary": "3D-1C 第6章机械力值测试数据统一导入与专业核对",
      "disposition": "completed",
      "decision_ref": "User accepted 3D-1C after independent verification and requested local closure only. Wait for further instructions.",
      "closed_at": "2026-12-17T08:47:40.076126Z"
    },
    {
      "task_id": "TASK_UNIFIED_BACK_20261217",
      "tier": "standard",
      "subject": "38854056dfcedda205912a92c335634d8889af6b",
      "summary": "Unify eight page Back actions and retain drafts",
      "disposition": "completed",
      "decision_ref": "User requested closing navigation task then moving Workspace folder shortcut",
      "closed_at": "2026-12-17T10:58:58.109432Z"
    },
    {
      "task_id": "TASK_WORKSPACE_FOLDER_20261217",
      "tier": "micro",
      "subject": "284328e2912682b886ebbd2f8e051afd3d73fe1f",
      "summary": "Move project folder shortcut beside Workspace title",
      "disposition": "completed",
      "decision_ref": "User confirmed closing the Workspace folder actions task after local delivery",
      "closed_at": "2026-12-17T13:36:12.731042Z"
    },
    {
      "task_id": "TASK_UI_3DR1_QUALITATIVE_RESULTS_TO_WORD",
      "tier": "high_risk",
      "subject": "8b6e82574a03e56b4c16967d1d65bd7acfc1a7ea",
      "summary": "3D-R1 普通定性结果确认、跨版本保护与第6章 Word 安全采用",
      "disposition": "completed",
      "decision_ref": "User accepted R1 second revision and explicitly authorized local CloseAndSubmit to R2 only. Do not push.",
      "closed_at": "2026-12-17T15:58:18.722266Z"
    },
    {
      "task_id": "TASK_UI_3DR2_UNIFIED_REPORT_NAVIGATION",
      "tier": "high_risk",
      "subject": "6b15b7c459d72076ad4b9580eacc5d0ce9b3562e",
      "summary": "3D-R2 统一 Report 入口与轻量导航",
      "disposition": "completed",
      "decision_ref": "User accepted 3D-R2 and approved local close and R3-A only",
      "closed_at": "2026-12-17T22:20:04.787262Z"
    },
    {
      "task_id": "TASK_PUBLIC_FOLDER_ACTION_CLARITY_20261218",
      "tier": "micro",
      "subject": "a8d2f031c19c52cf1ba947703f6c15eb5df448db",
      "summary": "Clarify public folder actions and keep interrupted Closed copies out of history",
      "disposition": "completed",
      "decision_ref": "User accepted the micro task and requested workflow closure on 2026-12-18",
      "closed_at": "2026-12-17T22:29:32.115633Z"
    },
    {
      "task_id": "TASK_OPEN_PUBLIC_FOLDER_SHORTCUT_20261218",
      "tier": "micro",
      "subject": "e0a253b6fdab948b682341e5d0a9b1e399fccfbd",
      "summary": "Open the current project's public directory from the Workspace dock",
      "disposition": "completed",
      "decision_ref": "User accepted the public folder shortcut and authorized remote synchronization on 2026-12-18",
      "closed_at": "2026-12-17T22:42:00.741367Z"
    },
    {
      "task_id": "TASK_UI_3DR3A_WORD_FORMAT_AND_LAYOUT_FIDELITY",
      "tier": "high_risk",
      "subject": "c510ab077cdd28ab27d02523d35d9c7dded5e0a8",
      "summary": "3D-R3-A 公共 Word 格式及版式保护",
      "disposition": "completed",
      "decision_ref": "User accepted 3D-R3-A and approved local close and R3-B only",
      "closed_at": "2026-12-17T22:56:26.600131Z"
    },
    {
      "task_id": "TASK_OPEN_SUBMITTED_CLOSED_FOLDER_20261218",
      "tier": "micro",
      "subject": "f65d2da0cec021494eb7490e6b2295e5839d9dfe",
      "summary": "Open the verified Closed folder beside Submit for Approval after submission",
      "disposition": "completed",
      "decision_ref": "User accepted the final Backup Closed and Encrypt Files revision and requested closure and remote synchronization on 2026-12-18",
      "closed_at": "2026-12-17T23:29:33.304809Z"
    },
    {
      "task_id": "TASK_WORKSPACE_FEE_YUAN_ICON_20261218",
      "tier": "micro",
      "subject": "bdd2592b03851545b926c01f89575b1385761e1f",
      "summary": "Use a yuan symbol for the Workspace Fee button",
      "disposition": "completed",
      "decision_ref": "User accepted the Fee yuan icon and requested closure and remote synchronization on 2026-12-18",
      "closed_at": "2026-12-17T23:37:43.014510Z"
    },
    {
      "task_id": "TASK_UI_3DR3B_REPORT_FACTS_AND_CONCLUSION_CONSISTENCY",
      "tier": "high_risk",
      "subject": "5608dac91f3bf88dcbd01dbba206d34002d8f642",
      "summary": "3D-R3-B 项目事实、Purpose、Conclusions 及跨章节一致性",
      "disposition": "completed",
      "decision_ref": "User accepted 3D-R3-B and approved local close and R2-B only",
      "closed_at": "2026-12-18T00:41:02.699817Z"
    },
    {
      "task_id": "TASK_UI_3DR2B_UNIFIED_FULL_REPORT_WORKSPACE",
      "tier": "high_risk",
      "subject": "e24d3c78f9c6999ae670e531060b65bf00cd8723",
      "summary": "3D-R2-B 删除轻量报告页面，统一完整 Report 入口及编辑流程",
      "disposition": "completed",
      "decision_ref": "用户正式批准 R2-B 本地关闭，侧边窗口独立验收通过，接受当前性能，目标行可见时间留待后续专项优化。不推送，不接续新任务。",
      "closed_at": "2026-12-18T02:23:00.288724Z"
    },
    {
      "task_id": "TASK_PUBLIC_SYNC_AND_ARCHIVE_SAFEGUARDS_20261218",
      "tier": "high_risk",
      "subject": "9cad4daf2229e22129d9e529d8213546b934389d",
      "summary": "Per-file public sync approvals, local backups and authoritative Closed archive safeguards",
      "disposition": "completed",
      "decision_ref": "User accepted the Sync to Open revision and authorized completed close and fast-forward publication to origin/master.",
      "closed_at": "2026-12-18T03:32:24.193784Z"
    },
    {
      "task_id": "TASK_UI_3DR3C_REPORT_EQUIPMENT_NAMING_AND_RELEASE",
      "tier": "high_risk",
      "subject": "fa79a465d0b97e8fc1b2aaa8a15f0cb601e4714b",
      "summary": "3D-R3-C 报告设备、标题命名、修订及发行一致性优化",
      "disposition": "completed",
      "decision_ref": "User approved local R3-C close and R4 handoff in this thread",
      "closed_at": "2026-12-18T05:02:47.547573Z"
    },
    {
      "task_id": "TASK_UI_3DR4_GROUP_PHOTOS_AND_FIGURES",
      "tier": "high_risk",
      "subject": "39e88063920e88a6e970527f473c9216495538f9",
      "summary": "3D-R4 Group 测试照片、图组、图注模板及全篇图片编号优化",
      "disposition": "completed",
      "decision_ref": "User accepted R4 Revise and authorized local close only and R3-C-FIX as independent high-risk main task. No push.",
      "closed_at": "2026-12-18T06:47:28.924521Z"
    },
    {
      "task_id": "TASK_UI_3DR3C_FIX_RELEASE_VALIDATION",
      "tier": "high_risk",
      "subject": "f85e72349147adfa54b3c98958623fdfac43cc01",
      "summary": "3D-R3-C-FIX 报告修订、版本、设备及发行保护补充修复",
      "disposition": "completed",
      "decision_ref": "用户已验收 3D-R3-C-FIX，明确批准仅本地关闭 TASK_UI_3DR3C_FIX_RELEASE_VALIDATION，不推送、不接续新任务，保留验收资料和运行环境。",
      "closed_at": "2026-12-18T07:57:56.509825Z"
    },
    {
      "task_id": "TASK_LTR_PREVIEW_TITLE",
      "tier": "micro",
      "subject": "b42c9341092de7b31c53208a3445e35524493c06",
      "summary": "Remove redundant LTR preview heading",
      "disposition": "completed",
      "decision_ref": "User accepted the revision and explicitly requested local-only closure.",
      "closed_at": "2026-12-18T13:42:27.646825Z"
    },
    {
      "task_id": "TASK_LTR_WORKBOOK_PATH_TOOLTIP",
      "tier": "micro",
      "subject": "b788ce940ba62c9189e05f43563c2b0223a6587e",
      "summary": "Move the LTR workbook path into its button tooltip",
      "disposition": "completed",
      "decision_ref": "User accepted the result and requested local-only closure of this micro task.",
      "closed_at": "2026-12-18T13:48:51.789369Z"
    },
    {
      "task_id": "TASK_UI_3DR4B1_REPORT_STATE_AND_WRITE_CONTRACT",
      "tier": "high_risk",
      "subject": "876f530569e881c5f6b4255ee9a9e4c312f0c688",
      "summary": "3D-R4-B1 统一报告状态、写入范围与预览契约",
      "disposition": "completed",
      "decision_ref": "User approved local closure of 3D-R4-B1 after independent acceptance, no publication or successor",
      "closed_at": "2026-12-18T14:19:53.501538Z"
    },
    {
      "task_id": "TASK_LTR_BASIC_INFO_BUTTON",
      "tier": "micro",
      "subject": "650156d2627a5945323fee352e9ea4e3727e530e",
      "summary": "Link the LTR comparison header to Basic Information",
      "disposition": "completed",
      "decision_ref": "User explicitly accepted and requested completed closure.",
      "closed_at": "2026-12-18T14:29:05.460899Z"
    },
    {
      "task_id": "TASK_LTR_PREVIEW_SPEED",
      "tier": "standard",
      "subject": "4c5f1e353b743e21375f8cf0f4a521502b3df5a7",
      "summary": "Speed up the read-only Workspace LTR preview",
      "disposition": "completed",
      "decision_ref": "User confirmed: close LTR preview performance task",
      "closed_at": "2026-12-18T14:50:22.528214Z"
    },
    {
      "task_id": "TASK_UI_3DR4B2P1_ISOLATED_WORD_PREVIEW",
      "tier": "high_risk",
      "subject": "9a1a9d07b0bcb6f26af5df5003e2439852eefe2c",
      "summary": "3D-R4-B2-P1 真实 Word 隔离预览技术验证",
      "disposition": "completed",
      "decision_ref": "User accepted P1; close locally and start only B2-T",
      "closed_at": "2026-12-18T22:13:21.140793Z"
    },
    {
      "task_id": "TASK_PROJECT_INFO_REVIEW_ENTRY",
      "tier": "micro",
      "subject": "ab0dc3db49ed63c1373af81d662d88458fe52b74",
      "summary": "Merge the source review reminder into Project Info",
      "disposition": "completed",
      "decision_ref": "User accepted Project Info reminder and requested local-only closure",
      "closed_at": "2026-12-18T23:21:17.668050Z"
    },
    {
      "task_id": "TASK_LTR_PROJECT_INFO_TOOLTIP",
      "tier": "micro",
      "subject": "476f8cc03e286707663d2465bbe1b409a2a8bbd9",
      "summary": "Match the LTR Project Info tooltip to the page title",
      "disposition": "completed",
      "decision_ref": "User accepted the LTR Project Info tooltip and requested local-only closure",
      "closed_at": "2026-12-18T23:27:22.617840Z"
    },
    {
      "task_id": "TASK_UI_3DR4B2T_RESULTS_TABLE_AND_CONFIRMATION",
      "tier": "high_risk",
      "subject": "337231c052ec03b59133bdb6e72ad563f9160fb7",
      "summary": "3D-R4-B2-T 第6章紧凑结果表格及签认交互",
      "disposition": "completed",
      "decision_ref": "User accepted 3D-R4-B2-T and both follow-up revisions. Close this task locally only. Do not push.",
      "closed_at": "2026-12-19T00:24:18.091085Z"
    },
    {
      "task_id": "TASK_WORKSPACE_SCROLL_LAYOUT",
      "tier": "standard",
      "subject": "dba36394517b68dd542138fd9a8015ed9f1cf6c9",
      "summary": "Keep workspace completion and pagination bars visible with one main vertical scroll",
      "disposition": "completed",
      "decision_ref": "User accepted the layout task and explicitly requested local-only closure without pushing.",
      "closed_at": "2026-12-19T01:05:22.684160Z"
    },
    {
      "task_id": "TASK_UI_3DR4B2P2_REPORT_DRAFT_COMPOSITION",
      "tier": "high_risk",
      "subject": "cc2e5f634e94b98b966e760a0fa31e0e8569f53f",
      "summary": "3D-R4-B2-P2 0–8章完整草稿、未保存章节、照片与图号合成及写入预演",
      "disposition": "completed",
      "decision_ref": "用户确认 3D-R4-B2-P2 已通过侧边窗口独立验收，仅在本地正式关闭，不推送，不接续新任务。",
      "closed_at": "2026-12-19T05:18:15.115610Z"
    },
    {
      "task_id": "TASK_REPORT_PREVIEW_EYE_ICON",
      "tier": "micro",
      "subject": "0f5fbd74bcbbda077c00f9da8722e161823311ee",
      "summary": "Use an eye icon for Preview report",
      "disposition": "completed",
      "decision_ref": "User accepted the Preview report eye icon and requested task closure.",
      "closed_at": "2026-12-19T06:45:53.965505Z"
    },
    {
      "task_id": "TASK_PROJECTS_PINNED_COLUMNS",
      "tier": "micro",
      "subject": "4ef6217fe795bc41fb050cb060698cd99bdbef27",
      "summary": "Pin Project ID and Action in the Projects list",
      "disposition": "completed",
      "decision_ref": "User accepted the Projects pinned columns and requested local-only closure without pushing.",
      "closed_at": "2026-12-19T23:30:49.612716Z"
    },
    {
      "task_id": "TASK_UI_3DR4B3A_UNIFIED_REPORT_SAVE_PLAN",
      "tier": "high_risk",
      "subject": "4f5c3d180af121f757eee2dc032a2b46ade781ba",
      "summary": "3D-R4-B3-A 全报告统一保存范围、输入版本和隔离构造验证",
      "disposition": "completed",
      "decision_ref": "User accepted final B3-A and authorized local close and B3-B only without publication",
      "closed_at": "2026-12-20T01:11:24.850953Z"
    },
    {
      "task_id": "TASK_TEMPERATURE_ACTION_ICONS",
      "tier": "micro",
      "subject": "fe3f8c9952b43ea8dbbc3a14e6e048168af0bca6",
      "summary": "Temperature Rise action icons",
      "disposition": "completed",
      "decision_ref": "User accepted the Temperature Rise changes and authorized local-only closure without pushing.",
      "closed_at": "2026-12-20T13:24:37.968800Z"
    },
    {
      "task_id": "TASK_UI_3DR4B3B_INCREMENTAL_REPORT_SAVE",
      "tier": "high_risk",
      "subject": "43c810256faa60915f79c1392a5f6a88b8d371cb",
      "summary": "3D-R4-B3-B 阶段性报告创建、跨章节联合保存及现有预览同步",
      "disposition": "completed",
      "decision_ref": "用户确认仅本地关闭，阶段验收范围截至 B3-B.4。B3-B.5、B3-B.6 及后续仍待独立立项，暂停开发，进入综合人工冒烟。",
      "closed_at": "2026-12-21T12:12:38.599817Z"
    },
    {
      "task_id": "TASK_TEMPERATURE_PREVIEW_FIVE_ROWS",
      "tier": "micro",
      "subject": "0b9937254d84cbcbf1388a984141cfbb5c917e4d",
      "summary": "Compact scanner data preview to five rows",
      "disposition": "completed",
      "decision_ref": "completed",
      "closed_at": "2026-12-21T23:13:40.926841Z"
    },
    {
      "task_id": "TASK_TEMPERATURE_RESULTS_FOLDER",
      "tier": "standard",
      "subject": "87c5159834d7f1f6281840701a9249e7bd4bbe45",
      "summary": "Save and import temperature results as a folder",
      "disposition": "completed",
      "decision_ref": "User confirmed closing Download Results; keep previously local-only commits unpublished",
      "closed_at": "2026-12-22T00:06:19.642305Z"
    },
    {
      "task_id": "TASK_REPORT_CHAPTER_SCROLL_PILOT",
      "tier": "standard",
      "subject": "d4997b9300e61c95fc7567a94c25c129215841bd",
      "summary": "Pilot a single vertical scroll in Report chapters 3 and 7",
      "disposition": "completed",
      "decision_ref": "User accepted Report chapters 3 and 7 layout and explicitly authorized completed closure and publication.",
      "closed_at": "2026-12-22T11:25:01.926096Z"
    },
    {
      "task_id": "TASK_REPORT_EQUIPMENT_ID_ONLY_FILL",
      "tier": "micro",
      "subject": "9d1c766fecdabeb79d923d7eb56df5e47c0ad74f",
      "summary": "Fill verified ID-only equipment rows on Check equipment",
      "disposition": "completed",
      "decision_ref": "User accepted equipment autofill and explicitly authorized completed closure and fast-forward publication to origin/master.",
      "closed_at": "2026-12-22T11:25:19.124271Z"
    },
    {
      "task_id": "TASK_REPORT_CHAPTER_45_TABLE_SCROLL",
      "tier": "standard",
      "subject": "4e0e4c078c20e072cbe04be743777c31f73d05c5",
      "summary": "Adopt shared table scrolling for Report chapters 4 and 5",
      "disposition": "completed",
      "decision_ref": "User accepted Report Chapters 4 and 5 and authorized publishing the completed task.",
      "closed_at": "2026-12-22T12:13:28.318153Z"
    },
    {
      "task_id": "TASK_REPORT_CHAPTER_6_SCROLL",
      "tier": "standard",
      "subject": "a36e47eab7ebe482f3616b0ba47e1ac9e425640a",
      "summary": "Single vertical scroll in Report Chapter 6 test results",
      "disposition": "completed",
      "decision_ref": "User accepted Chapter 6 scroll layout and authorized closure after both isolated Comment return paths passed.",
      "closed_at": "2026-12-22T12:52:50.909740Z"
    },
    {
      "task_id": "TASK_REPORT_NAVIGATION_STABILITY",
      "tier": "standard",
      "subject": "211941239647ce155442bf4e26800860a741e728",
      "summary": "Keep Report chapter navigation stable when changing sections",
      "disposition": "completed",
      "decision_ref": "User explicitly authorized publication to origin/master after accepting Report navigation stability.",
      "closed_at": "2026-12-22T13:19:46.382648Z"
    },
    {
      "task_id": "TASK_APPLICATION_FORM_PROJECT_REFRESH",
      "tier": "standard",
      "subject": "9872faf9ff32ba530dff1d38c88b40400093052a",
      "summary": "Prefill application specifications and refresh Word from confirmed project information",
      "disposition": "completed",
      "decision_ref": "User explicitly instructed task closure after verified Application Form delivery.",
      "closed_at": "2026-12-22T15:24:41.688508Z"
    },
    {
      "task_id": "TASK_SYNC_OPEN_LONG_UNC",
      "tier": "high_risk",
      "subject": "df2556dc1f330f857abd7141ed230bac5b21f441",
      "summary": "Support long UNC paths in Sync to Open",
      "disposition": "completed",
      "decision_ref": "用户确认：关闭任务",
      "closed_at": "2026-12-22T23:10:04.533930Z"
    },
    {
      "task_id": "TASK_REPORT_INITIAL_REVISION_DEFAULTS",
      "tier": "micro",
      "subject": "33ec80c5577dcebe6da46d6528cae6b9ec641bdb",
      "summary": "Prefill unpublished Rev. A record upon entering Report chapter 8",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed local closure of the original micro task and activation of the archive task, without publication.",
      "closed_at": "2026-12-23T01:02:10.128777Z"
    },
    {
      "task_id": "TASK_REPORT_REVISION_ARCHIVE",
      "tier": "high_risk",
      "subject": "7ae8b70b8deeb4ee81ec88a2d198f93ae3769126",
      "summary": "Allow Chapter 8 removal of unsaved rows and recoverable archive of the latest unissued revision",
      "disposition": "completed",
      "decision_ref": "User accepted Chapter 8 revision archive and authorized closing the task and publishing master to origin/master.",
      "closed_at": "2026-12-23T02:11:18.530718Z"
    },
    {
      "task_id": "TASK_APPLICATION_FORM_FULL_REFRESH",
      "tier": "high_risk",
      "subject": "1e43ca9b383fb19dda8b387ae61d560ee6654130",
      "summary": "Regenerate the complete Application Form from confirmed project information",
      "disposition": "completed",
      "decision_ref": "User requested final close of TASK_APPLICATION_FORM_FULL_REFRESH after delivery of the verified Basic Information paired rows and Application Form refresh.",
      "closed_at": "2026-12-23T10:58:30.128721Z"
    },
    {
      "task_id": "TASK_APPLICATION_FORM_SAVED_SECTION2",
      "tier": "standard",
      "subject": "0f8d6c435ae5704cfc00de3fd3994c0524cefeab",
      "summary": "Verify saved Application Form laboratory fields before replacement",
      "disposition": "completed",
      "decision_ref": "User explicitly confirmed closing the Application Form task",
      "closed_at": "2026-12-24T11:03:20.883162Z"
    },
    {
      "task_id": "TASK_FEE_HOURLY_RATE_CONFIRM",
      "tier": "micro",
      "subject": "06ec9fd894542519cb3b62e5514d188a4e6a3837",
      "summary": "Persist the displayed lab hourly rate before confirming Fee Evaluation",
      "disposition": "completed",
      "decision_ref": "用户确认费率确认任务可以关闭",
      "closed_at": "2026-12-24T11:17:45.030932Z"
    },
    {
      "task_id": "TASK_APPLICATION_FORM_DISK_HANDOFF",
      "tier": "standard",
      "subject": "d7dc2ed19c1b5171becfce1ef02ca051629d5b6c",
      "summary": "Persist and verify the exact generated Application Form package before publication",
      "disposition": "completed",
      "decision_ref": "User requested closing the Application Form task and pushing for expert diagnosis.",
      "closed_at": "2026-12-25T03:18:12.735879Z"
    },
    {
      "task_id": "TASK_MICRO_DIAGNOSTICS_GUIDELINE",
      "tier": "micro",
      "subject": "d41c87fcce6250c5c41c8f4c667d30b16f8af536",
      "summary": "Add one project guideline for useful exported diagnostics",
      "disposition": "completed",
      "decision_ref": "User accepted TASK_MICRO_DIAGNOSTICS_GUIDELINE and explicitly requested local-only closure to release the micro slot. Preserve the Word task. No push.",
      "closed_at": "2026-12-26T07:31:11.462767Z"
    },
    {
      "task_id": "TASK_WORKSPACE_GROUP_NOTES_FONT",
      "tier": "micro",
      "subject": "38138c686127f254afa0314c5c5bab29e4bdbc02",
      "summary": "Match Workspace group notes typography to the surrounding Matrix",
      "disposition": "completed",
      "decision_ref": "User accepted Workspace notes font and requested local-only close of TASK_WORKSPACE_GROUP_NOTES_FONT without push.",
      "closed_at": "2026-12-26T07:50:23.083104Z"
    },
    {
      "task_id": "TASK_WORD_OUTPUT_COMPLETION",
      "tier": "standard",
      "subject": "8bce9313fb6d32e09995c39498481549f8e0c8da",
      "summary": "Verify Word save and export artifacts while the owning document is still open",
      "disposition": "completed",
      "decision_ref": "用户明确要求关闭任务，按本任务不推送远端的要求仅本地关闭，公司电脑实测待后续反馈",
      "closed_at": "2026-12-26T09:56:28.017146Z"
    },
    {
      "task_id": "TASK_WORKSPACE_GROUP_PROGRESS_AND_TEST_STATUS",
      "tier": "high_risk",
      "subject": "1bc1d9a021bdaa7bfe7094f454540fe1bdb2667f",
      "summary": "Workspace 组别执行进度及 Test Status 自动汇总",
      "disposition": "completed",
      "decision_ref": "用户确认 W1-A、W1-B 及两轮补修独立验收通过，004 全部 84 步人工 Fail、Word 正文回执、30 步 LLCR 判据差异与历史保护复验通过。批准仅本地正式关闭，不推送。保留验收资料及 c60fa284 中的验收记录。后续优化项为大型项目 Projects 首次加载性能（低负载耗时增加 26.8%，当前绝对耗时已接受）和状态文字精简（Historical 展示、重复 Review pending）。",
      "closed_at": "2026-12-26T13:25:05.418664Z"
    },
    {
      "task_id": "TASK_UX01_REPORT_WORKSPACE_BATCH1",
      "tier": "high_risk",
      "subject": "5aff90c66329f85f93f4c2435c6e57a879916c59",
      "summary": "UX-01 第一批 Report 与 Workspace 统一回执、部分保存、定位及安全续写",
      "disposition": "completed",
      "decision_ref": "用户明确批准仅在本地正式关闭 TASK_UX01_REPORT_WORKSPACE_BATCH1。FR-022、FR-023 已通过侧边独立复验（45 键、16 份 Word 见证稿、18 次缩窗）。保留全部验收资料和工作树，继续跟踪 Windows 真实 IME、A29 真人试用、G2 末行轻微裁切及 Python 3.11 UNC 差异。释放主名额，不推送、不启动后续专项。",
      "closed_at": "2026-12-27T00:08:54.536726Z"
    },
    {
      "task_id": "TASK_WORKSPACE_GROUP_EXCEPTIONS_AND_HISTORY",
      "tier": "high_risk",
      "subject": "c2e45cd8ff2b108e1735ac2349ea1e97b857bf74",
      "summary": "Workspace组别暂停、中止、恢复及补测管理",
      "disposition": "completed",
      "decision_ref": "用户明确授权：建议结束 W1-C，正式授权关闭。沿用本轮不推送远端的限制，仅本地关闭。",
      "closed_at": "2026-12-27T06:56:15.441059Z"
    },
    {
      "task_id": "TASK_UX02_REPORT_WORKSPACE",
      "tier": "high_risk",
      "subject": "b6848b629abfa044fae228be4d5f6b35da6dabfe",
      "summary": "UX-02 工程依据核对、快捷录入与步骤状态可视化，含报告快捷确认增补",
      "disposition": "completed",
      "decision_ref": "用户明确批准仅本地正式关闭 UX-02，侧窗独立复验通过。保留 tmp/ux02、tmp/u2side7、m0009 和工作树。跟踪真人 IME、真实温升、J09、窄窗定位、冲突重试焦点及收料间歇测试。正式启动 RPT-01，不推送。",
      "closed_at": "2026-12-27T16:47:10.784229Z"
    },
    {
      "task_id": "TASK_RPT01_APPLICATION_REPORT_ONE_WAY_OUTPUT",
      "tier": "high_risk",
      "subject": "3a3a60d7bc8447c38657910d61d15ada9ef8078c",
      "summary": "RPT-01｜申请单与报告独立数据管理及 Word 单向输出架构重构",
      "disposition": "completed",
      "decision_ref": "用户确认 RPT-01 独立复验通过，批准仅本地正式关闭，释放主任务名额，不推送。保留全部验收资料及工作树（tmp/rpt01、rpt01rev、rp1side、rp1rv、rp1x）。保留两项非阻断跟踪：Office RPC/COM 异常根因待查（tmp/rpt01/revise1/Office-follow-up-CN.md）；旧上传入口拒绝错号文件后 assets 残留未登记副本，跟踪暂存及失败清理（RPT-FR-002，tmp/rp1x/verification.json、tmp/rp1x/material2/proof.json），未见错误登记或材料误采。",
      "closed_at": "2026-12-28T11:57:50.608137Z"
    },
    {
      "task_id": "TASK_WORD_WORK_DIRECTORY_COMPATIBILITY",
      "tier": "high_risk",
      "subject": "e7e9dd8374f6c66dace88acf19ff5e7047fa9e95",
      "summary": "Word 工作目录兼容性修复，限申请单回填及报告 PDF 预览与对应目录对照",
      "disposition": "completed",
      "decision_ref": "用户明确确认仅本地关闭已集成的旧任务，保留工作树和验收记录，不推送；随后启动申请单与报告单向输出新专项。",
      "closed_at": "2026-12-29T01:04:06.210362Z"
    },
    {
      "task_id": "TASK_FORM_IMPORT_ACTION",
      "tier": "micro",
      "subject": "d4e8f17036bc29e2a0dd96b425e5e5cdbcdbf7eb",
      "summary": "在生成文件列表直接显示缺失申请单底稿的导入操作",
      "disposition": "completed",
      "decision_ref": "用户明确确认仅本地关闭已集成的旧任务，保留工作树和验收记录，不推送；随后启动申请单与报告单向输出新专项。",
      "closed_at": "2026-12-29T01:04:15.834569Z"
    },
    {
      "task_id": "TASK_WORD_ONE_WAY_OUTPUT_EXIT",
      "tier": "high_risk",
      "subject": "a57d1646b0f7b10c64fa69d669d5fe588710b5a5",
      "summary": "申请单与报告单向输出架构纠偏及旧 Word 副本管理退出",
      "disposition": "completed",
      "decision_ref": "用户明确要求关闭已本地集成的专项。按该专项既有约束仅本地关闭，保留工作树及验收记录，不推送。",
      "closed_at": "2026-12-29T05:12:09.789127Z"
    },
    {
      "task_id": "TASK_REPORT_LEGACY_DRAFT_ENTRY",
      "tier": "high_risk",
      "subject": "df745371bfe36e5945d044d861ed6e680f62db96",
      "summary": "恢复旧项目报告入口与独立草稿初始化",
      "disposition": "completed",
      "decision_ref": "用户在侧窗口确认验收通过并授权仅本地关闭，保留工作树和全部验收记录，不推送（侧窗口 01a2bfd7-b941-70a2-9537-c99ad8208235）。",
      "closed_at": "2026-12-29T07:12:00.360521Z"
    },
    {
      "task_id": "TASK_ACTION_BUTTON_SPINNER",
      "tier": "micro",
      "subject": "f35965ec8e3b8d6ea06f71289fea7a0feb09d775",
      "summary": "美化保存和创建文件等按钮的等待图标",
      "disposition": "completed",
      "decision_ref": "用户确认关闭这个微任务，只在本地关闭，不推送。",
      "closed_at": "2026-12-29T08:13:16.173407Z"
    },
    {
      "task_id": "TASK_P0_OUTPUT_INDEPENDENCE",
      "tier": "high_risk",
      "subject": "618f1834bba1dea52f5410b9c8398b9311ae06f4",
      "summary": "P0 测试记录、费用表与正式提交解除旧普通文件路径依赖",
      "disposition": "completed",
      "decision_ref": "用户确认仅本地关闭 P0，保留任务工作树和验收记录，不推送。",
      "closed_at": "2026-12-29T11:49:59.509833Z"
    },
    {
      "task_id": "TASK_P1_LLCR_MEASUREMENT_LOOP",
      "tier": "high_risk",
      "subject": "6041b4f7a323bfd1140cfdf4692080554f43b380",
      "summary": "P1 LLCR 经导入审核、结果追溯到普通记录重建",
      "disposition": "completed",
      "decision_ref": "用户确认仅本地关闭 P1 LLCR，保留工作树和验收记录，不推送。",
      "closed_at": "2026-12-29T14:31:25.599597Z"
    },
    {
      "task_id": "TASK_P1_CR_MEASUREMENT_LOOP",
      "tier": "high_risk",
      "subject": "fa23dfc489db30a7dda396b939fe84a51e3805d8",
      "summary": "P1 CR 已审核实测、复测与普通表单重建",
      "disposition": "completed",
      "decision_ref": "用户明确确认仅本地关闭 P1 CR，保留任务工作树和验收记录。",
      "closed_at": "2026-12-29T15:47:03.240359Z"
    },
    {
      "task_id": "TASK_LEGACY_REPORT_RESUME_METADATA",
      "tier": "standard",
      "subject": "6318c43ad69dd2ac79fe019c794a9d2c847904e4",
      "summary": "Resume verified legacy reports across harmless Word statistics changes",
      "disposition": "completed",
      "decision_ref": "User confirmed closure and network release",
      "closed_at": "2026-12-29T16:18:20.642584Z"
    }
  ],
  "tasks": {
    "TASK_CURRENT_MATRIX_FOUNDATION": {
      "slot": "main",
      "state": "ready_for_close",
      "worktree": "C:\\Users\\White\\.codex\\visualizations\\2026\\12\\30\\01a2c510-2dde-7a33-a17f-912080b1c1e4\\p01",
      "branch": "codex/current-matrix-foundation",
      "resources": [
        "matrix-identity",
        "project-library-portability",
        "test-workspace"
      ],
      "integrated_head": "5aee24ef4215591c3732ee0d5f8889af6aad4143",
      "task": {
        "task_id": "TASK_CURRENT_MATRIX_FOUNDATION",
        "summary": "ConnLab current Matrix and test workspace refactor, starting with P0 portability baselines and P1 stable step identity",
        "tier": "high_risk",
        "route": "full_chain",
        "scope": "Staged current-plan identity, execution, results, isolated migration, portable library roundtrips, downstream compatibility and one-way output. No changes to live business data.",
        "scope_paths": [
          "backend/application",
          "backend/domain",
          "backend/api",
          "backend/infrastructure/storage",
          "backend/infrastructure/project_library",
          "backend/infrastructure/office/report_authoring",
          "backend/modules/test_plan",
          "tests/integration",
          "tests/unit",
          "tests/fixtures",
          "docs/architecture",
          "docs/operational",
          "docs/PROJECT_CONTEXT.md",
          "frontend/src/features/report-workspace",
          "frontend/src/features/matrix-editor",
          "frontend/src/features/project-workbench",
          "frontend/src/api",
          "frontend/src/pages/ProjectReportWorkspacePage.tsx"
        ],
        "risk_reasons": [
          "Cross-module data identity and persistence migration, portability, stale writes and output safety"
        ],
        "activation_head": "6d10ed2e144ffe0a29f115b4a529abbd964d824a",
        "started_at": "2026-12-31T00:03:07.955511Z",
        "updated_at": "2026-12-31T09:45:59.545796Z",
        "checkpoint": {
          "schema": "connlab.sol-task-checkpoint",
          "version": 1,
          "task_id": "TASK_CURRENT_MATRIX_FOUNDATION",
          "stage": "revision",
          "status": "running",
          "summary": "User-directed R22-R25 and P3 through P6 continuous implementation, review and local integration",
          "requires_user": false
        },
        "report": {
          "schema": "connlab.sol-task-report",
          "version": 1,
          "task_id": "TASK_CURRENT_MATRIX_FOUNDATION",
          "subject": "077dd76b11fa958cf8789bc81d29a37ebf1c8cd8",
          "summary": "P3-P6. Single active Matrix and one current editable workspace for new ordinary plans, protected legacy originals and isolated library transfer. Tables, step results and output share current facts, including explicit coverage and manual text. Ordinary Word generation and customer review check current input and interrupted installations. Retired working-history comparison, rollback and Engineering basis paths. Local delivery only. Existing live projects not converted or deleted.",
          "scope_ok": true,
          "changed_paths": [
            "backend/api/dependencies.py",
            "backend/api/routes_internal_report.py",
            "backend/api/routes_report_authoring.py",
            "backend/api/routes_worksheet_drafts.py",
            "backend/application/confirmed_matrix_authority_service.py",
            "backend/application/group_completion_service.py",
            "backend/application/group_management.py",
            "backend/application/matrix_editor_session_draft_state.py",
            "backend/application/matrix_editor_session_publication.py",
            "backend/application/matrix_editor_session_service.py",
            "backend/application/matrix_revision_flow_service.py",
            "backend/application/report_authoring/chapters.py",
            "backend/application/report_authoring/delivery.py",
            "backend/application/report_authoring/document_review.py",
            "backend/application/report_authoring/internal_content.py",
            "backend/application/report_authoring/internal_output.py",
            "backend/application/report_authoring/internal_state.py",
            "backend/application/report_authoring/internal_transfer.py",
            "backend/application/report_authoring/llcr_projection.py",
            "backend/application/report_authoring/photo_evidence.py",
            "backend/application/report_authoring/results_worksheet.py",
            "backend/application/report_authoring/save_plan.py",
            "backend/application/report_authoring/service.py",
            "backend/application/report_authoring/step_execution.py",
            "backend/application/report_authoring/summary_values.py",
            "backend/application/report_authoring/summary_workspace.py",
            "backend/application/report_authoring/table_comparison.py",
            "backend/application/report_authoring/tables.py",
            "backend/application/report_authoring/version_comparison.py",
            "backend/application/report_authoring/worksheet_basis.py",
            "backend/domain/group_management.py",
            "backend/domain/results_worksheet.py",
            "backend/infrastructure/office/report_authoring/project_word.py",
            "backend/infrastructure/office/report_authoring/worksheet_context.py",
            "backend/infrastructure/office/report_authoring/worksheet_writer.py",
            "backend/infrastructure/project_library/ownership.py",
            "backend/infrastructure/storage/models_report_authoring.py",
            "backend/infrastructure/storage/repositories/confirmed_matrix_authority.py",
            "backend/infrastructure/storage/repositories/current_matrix.py",
            "backend/infrastructure/storage/repositories/progress_reads.py",
            "backend/infrastructure/storage/repositories/report_authoring.py",
            "backend/infrastructure/storage/repositories/results_worksheet.py",
            "docs/architecture/current_matrix_baseline.md",
            "frontend/src/api/internalReport.ts",
            "frontend/src/api/reportAuthoring.ts",
            "frontend/src/api/worksheetBasis.ts",
            "frontend/src/features/matrix-editor/MatrixDefinition.test.tsx",
            "frontend/src/features/matrix-editor/MatrixEditorWorkspace.confirmProtection.test.tsx",
            "frontend/src/features/matrix-editor/MatrixEditorWorkspace.tsx",
            "frontend/src/features/matrix-editor/MatrixRevisionReview.tsx",
            "frontend/src/features/project-workbench/ProjectWorkbenchMatrixProjectionPanel.tsx",
            "frontend/src/features/report-workspace/BasisComparison.tsx",
            "frontend/src/features/report-workspace/InternalReport.test.tsx",
            "frontend/src/features/report-workspace/InternalReportDialog.tsx",
            "frontend/src/features/report-workspace/ReportContentEditor.tsx",
            "frontend/src/features/report-workspace/ReportReceiptFeedback.tsx",
            "frontend/src/features/report-workspace/ReportTableFormat.tsx",
            "frontend/src/features/report-workspace/ReportWorkingCopy.test.tsx",
            "frontend/src/features/report-workspace/ReportWorkspace.tsx",
            "frontend/src/features/report-workspace/ResultsWorksheet.tsx",
            "frontend/src/features/report-workspace/TestedProgress.tsx",
            "frontend/src/features/report-workspace/WorksheetBasis.test.tsx",
            "frontend/src/features/report-workspace/WorksheetBasis.tsx",
            "frontend/src/features/report-workspace/WorksheetCells.tsx",
            "frontend/src/features/report-workspace/WorksheetDirect.test.tsx",
            "frontend/src/features/report-workspace/WorksheetQuick.test.tsx",
            "frontend/src/features/report-workspace/WorksheetStepDetails.tsx",
            "frontend/src/features/report-workspace/internalReport.css",
            "frontend/src/features/report-workspace/useLiveReport.ts",
            "frontend/src/features/report-workspace/useReportSave.tsx",
            "frontend/src/features/report-workspace/useWorksheetAdoption.ts",
            "frontend/src/features/report-workspace/worksheetBasis.css",
            "tests/integration/test_confirmed_matrix_authority_history_api.py",
            "tests/integration/test_current_coverage.py",
            "tests/integration/test_current_group_changes.py",
            "tests/integration/test_current_matrix_first_confirm.py",
            "tests/integration/test_current_matrix_method_changes.py",
            "tests/integration/test_current_matrix_sequence.py",
            "tests/integration/test_current_matrix_steps.py",
            "tests/integration/test_current_summary_workspace.py",
            "tests/integration/test_current_workspace_content.py",
            "tests/integration/test_current_workspace_customer.py",
            "tests/integration/test_current_workspace_portable.py",
            "tests/integration/test_current_workspace_receipts.py",
            "tests/integration/test_group_completion_api.py",
            "tests/integration/test_group_management.py",
            "tests/integration/test_internal_authoring.py",
            "tests/integration/test_internal_report_revision.py",
            "tests/integration/test_matrix_editor_session_api.py",
            "tests/integration/test_matrix_revision_impact.py",
            "tests/integration/test_retest_completion_time.py",
            "tests/integration/test_worksheet_basis.py",
            "tests/integration/test_worksheet_tested_confirmation.py",
            "tests/unit/report_authoring/test_current_content.py",
            "tests/unit/test_confirmed_matrix_authority_service.py",
            "tests/unit/test_matrix_editor_session_service.py"
          ],
          "validation": [
            {
              "suite": "Current plan and workspace",
              "result": "P3 group changes, true condition changes, protection, extraction and restore/re-export, R22-R25 and value conflicts covered. No backfill from generated Word. P6 88 passed across current/legacy reports, receipts, portable workspaces, customer projection, worksheet protection and issued originals. The full non-Office Python run stopped at sandbox WinError 5; the affected workspace suite passed with 48 cases under the project interpreter. Scoped regression evidence only.",
              "status": "passed"
            },
            {
              "suite": "Downstream",
              "result": "Project Python runner scoped non-Office regression: 282 passed, one Office case deselected and run separately. Professional measurements, retest dates, record generation, manual fees, current coverage and isolated portable library roundtrips. Existing tests and role checks used test-only originals, simulated approvals and independent temporary roots, not separate PCs or live submissions. Earlier receipt tests and UI red to green. Personal files and real project libraries untouched.",
              "status": "passed"
            },
            {
              "suite": "Frontend",
              "result": "Full Vitest 2619 passed, opt-in 80x8 Matrix profiler passed separately. Forced TypeScript build and Vite passed, with a large-chunk warning. An earlier Chapter 8 focus race was resolved by waiting for the existing asynchronous focus effect.",
              "status": "passed"
            },
            {
              "suite": "Browser and output",
              "result": "Chrome 833x821, two windows on loopback. Reordered temperature 3 to 1 in the second window. First window accepted 22.5 at the old row, refreshed 4/5/6 without page reload. Retained 5 pcs and operator wording. Changed to 23.5 after preview, generated physical DOCX with matching rows. Only name collision shows overwrite, History or cancel. Browser used a placeholder PDF; actual Word PDF validated separately.",
              "status": "passed"
            },
            {
              "suite": "Office",
              "result": "Installed Word with disposable data. Three selected Office cases and one new current-plan API-to-PDF case passed. PDF extracted by text flow, latest DOCX values checked. Windows COM exception traces 0x800706be/0x800706ba at cleanup despite successful test exits. No full Office gate, live release or external delivery.",
              "status": "passed"
            },
            {
              "suite": "Chapter 4 quantity-only warning",
              "status": "passed",
              "result": "On final 077dd76b contents 29 non-Office checks passed and the real Word preview case passed again. API and Chrome both removed false positive for 5 pcs, retained impact for 8 pcs, restored clear after correcting. Changed step order still blocks output. No broader text equivalence."
            }
          ],
          "roles": {
            "planner": {
              "status": "passed",
              "result": "Independent analysis of current plan and editable workspace ownership, legacy and issued material, transfer safety, Chapter 4-6 output conflicts and partial coverage. Scoped P3-P6, no bulk conversion."
            },
            "developer": {
              "status": "passed",
              "result": "Implemented single Matrix and current workspace, interrupted receipt recovery, constrained customer reuse, retest date continuity, refreshed cross-window tables, targeted compatibility cleanup and regression coverage. Documented reversible scope and retained backup limits."
            },
            "reviewer": {
              "status": "passed",
              "result": "Independent review of P3-P6. Found stale customer review copies after Chapter 6 changes. Reproduced replay and interrupted recovery returning 200. Fixed by binding both checks to current results, confirmed 409 and preservation of installed files. Prior P6 review passed. Final independent review of quantity-only change passed."
            },
            "qa": {
              "status": "passed",
              "result": "Independent isolated API exercise: legacy package transfer, no working-history reads, one editable record, ordinary DOCX and private data, protected releases, stale customer requests after 20 to 22.5 and after unchecking Tested, no second conversion. Retained original file identities. Clean 077dd76b independent 7/7 targeted checks passed for equivalent quantities, wrong sequence, Chapter 5 limits, document consistency and reversals. Other checks unchanged and applicable."
            },
            "integrator": {
              "status": "passed",
              "result": "Independent preflight confirmed clean primary 4f7c36bb and clean registered 077dd76b with base ae89be10 and activation ancestor, five sequential commits, 96 paths in 18 reservations, primary board-only diff, no board edits on branch. Diff check and affected QA/Office logs verified. Local integration only; retain task at ready_for_close."
            }
          },
          "integration": {
            "status": "passed",
            "mode": "serial_local_merge",
            "subject": "077dd76b11fa958cf8789bc81d29a37ebf1c8cd8",
            "primary_before": "4f7c36bbefb9472a069a142e101291c012bb7665",
            "integrated_head": "5aee24ef4215591c3732ee0d5f8889af6aad4143",
            "recovered": false
          }
        }
      }
    }
  }
}
```
<!-- CONNLAB_EXECUTION_CONTROL_END -->

Historical boards, role evidence, and retired lane metadata are audit material only. They do not
authorize work, create WIP, or override this control block.

## Pending engineering-debt tasks ( backlog / not active )

These items are not in-flight; they are recorded here for prioritization. They do not
change the `active` field above.

### TASK_361B_TEST_RUNNER_INTERPRETER_ALIGNMENT

**Tier:** micro
**Revised from:** the stale broad test-environment proposal discovered during TASK_361A
**Goal:** Keep the supported test entry point on the same Python runtime as ConnLab development.

The original diagnosis was rechecked before implementation:

- `C:/PythonEnvs/connlab/.venv` is Python 3.11.9 and imports Tkinter 8.6 successfully; no
  dependency installation is needed.
- Office-dependent integration tests already use the `office_integration` marker. The normal gate
  excludes them and `-Suite Office` remains the explicit installed-Office check.
- WorkBuddy or Codex temporary-directory and safe-delete restrictions are host permissions, not
  ConnLab product behavior. They must be handled by the runner environment or an explicitly
  permitted pytest temp location, not by weakening repository cleanup or test semantics.

The remaining defect was limited to `scripts/run_tests.ps1`: it invoked the ambient `py` launcher,
which selected Python 3.13.3 instead of the Python 3.11.9 environment used by ConnLab. The revised
runner defaults to `C:/PythonEnvs/connlab/.venv/Scripts/python.exe`, supports an explicit
`-PythonExe` override, fails clearly when that interpreter is missing, and preserves the existing
normal/Office split.

**Validation:** the focused runner contract passes, and the complete non-Office Python gate passes
with 2954 tests, 7 skips, and 19 Office tests deselected on Python 3.11.9. No product code,
dependencies, Office implementation, or host safety policy changed.
