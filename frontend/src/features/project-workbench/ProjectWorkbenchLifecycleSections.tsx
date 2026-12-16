import { useMemo, useState, type ReactElement } from "react";
import { ActionButton } from "../../components/common/Actions";
import { UiIcon } from "../../components/common/UiIcon";
import { buildInitialMatrixRows } from "../matrix-editor/matrixEditorDraftModel";
import {
  buildEditorDraftPreview,
  type NoMatrixDraftPreviewGroupColumn,
  type NoMatrixDraftPreviewRow,
  type NoMatrixDraftPreviewToken,
} from "./editorDraftPreview";
import { createPortal } from "react-dom";
import type {
  MatrixEditorSessionDraft,
  ProjectCloseReasonCategory,
  ProjectOutputStatusSummary,
  ProjectTestPlanDraft,
  ProjectTestPlanDraftGroup,
  ProjectTestPlanDraftStep,
  PublicFolderWorkflowOperationType,
  TemporaryProjectDeletePreview,
} from "../../api/client";
import { ProjectWorkbenchCloseConfirmation } from "./ProjectWorkbenchCloseConfirmation";
import type {
  WorkbenchLifecycleActionsViewModel,
  WorkbenchLifecycleMode,
  WorkbenchLifecycleTab,
  WorkbenchLifecycleViewModel,
} from "./projectWorkbenchLifecycleSelectors";
import {
  ProjectFolderActionsSurface,
  ProjectFolderTaskList,
  type ProjectFolderHeaderAction,
} from "./ProjectFolderTaskList";
import type {
  ProjectFolderTaskActionTarget,
  ProjectFolderTaskKey,
  ProjectFolderTaskRow,
} from "./projectFolderTaskSelectors";
import type { ProjectRuntimeConsoleModel } from "./useProjectRuntimeConsoleModel";

export type SetupMaterialItem = {
  title: string;
  value: string;
  status: "ready" | "warning" | "blocked" | "neutral";
};

export function WorkbenchStageBanner({
  lifecycle,
  onOpenMatrixEditor,
  onOpenFeeEvaluation,
  onRefreshPackagePreview,
  onCollectRequestMaterial,
  onRefreshOfficialFolderCheck,
  onRepairOfficialFolderStructure,
  onRefreshPublicDriveUploadPreview,
  onUploadPublicDriveProjectFolder,
  onOpenSettings,
}: {
  lifecycle: WorkbenchLifecycleViewModel;
  onOpenMatrixEditor: () => void;
  onOpenFeeEvaluation: () => void;
  onRefreshPackagePreview: () => void;
  onCollectRequestMaterial: () => Promise<void>;
  onRefreshOfficialFolderCheck: () => Promise<void>;
  onRepairOfficialFolderStructure: () => Promise<void>;
  onRefreshPublicDriveUploadPreview: () => Promise<void>;
  onUploadPublicDriveProjectFolder: () => Promise<void>;
  onOpenSettings: () => void;
}): ReactElement {
  const actionHandler = getNextActionHandler(
    lifecycle.nextAction.actionTarget,
    onOpenMatrixEditor,
    onOpenFeeEvaluation,
    onRefreshPackagePreview,
    onCollectRequestMaterial,
    onRefreshOfficialFolderCheck,
    onRepairOfficialFolderStructure,
    onRefreshPublicDriveUploadPreview,
    onUploadPublicDriveProjectFolder,
    onOpenSettings
  );
  return (
    <section
      className={`runtime-console-stage-banner status-${lifecycle.nextAction.tone}`}
      aria-label="Current project stage"
    >
      <div>
        <p className="eyebrow">Current stage</p>
        <h3>{lifecycle.stageLabel}</h3>
        <p>{lifecycle.stageSummary}</p>
      </div>
      <div className="runtime-console-next-action">
        <span>Next action</span>
        <strong>{lifecycle.nextAction.title}</strong>
        <p>{lifecycle.nextAction.reason}</p>
        {actionHandler && lifecycle.nextAction.actionLabel ? (
          <button type="button" onClick={actionHandler}>
            {lifecycle.nextAction.actionLabel}
          </button>
        ) : null}
      </div>
    </section>
  );
}

export function WorkbenchModeTabs({
  activeMode,
  tabs,
  onSelect,
}: {
  activeMode: WorkbenchLifecycleMode;
  tabs: WorkbenchLifecycleTab[];
  onSelect: (mode: WorkbenchLifecycleMode) => void;
}): ReactElement | null {
  if (tabs.length < 2) {
    return null;
  }
  return (
    <div className="runtime-console-mode-tabs" role="tablist" aria-label="Workbench mode">
      {tabs.map((tab) => (
        <button
          key={tab.mode}
          type="button"
          role="tab"
          aria-selected={activeMode === tab.mode}
          className={activeMode === tab.mode ? "is-active" : ""}
          disabled={tab.disabled}
          title={tab.reason}
          onClick={() => onSelect(tab.mode)}
        >
          {tab.label}
        </button>
      ))}
    </div>
  );
}

export function ProjectOverviewMode({
  setupMaterials,
  lifecycle,
}: {
  setupMaterials: SetupMaterialItem[];
  lifecycle: WorkbenchLifecycleViewModel;
}): ReactElement {
  const blockers =
    lifecycle.nextAction.tone === "blocked" ? [lifecycle.nextAction.reason] : [];
  return (
    <section className="runtime-console-overview" aria-label="Project overview">
      <section className="runtime-console-overview-panel">
        <p className="eyebrow">Lifecycle summary</p>
        <h3>{lifecycle.stageLabel}</h3>
        <p>{lifecycle.stageSummary}</p>
      </section>
      <section className="runtime-console-readiness" aria-label="Overview readiness checklist">
        <div className="runtime-console-readiness-title">
          <p className="eyebrow">Project Folder</p>
          <strong>Controlled folder checklist</strong>
        </div>
        {setupMaterials.map((item) => (
          <RuntimeSetupItem key={item.title} item={item} />
        ))}
      </section>
      <section className="runtime-console-overview-panel">
        <p className="eyebrow">Current blockers</p>
        {blockers.length > 0 ? (
          <ul className="runtime-console-blocker-list">
            {blockers.map((blocker) => (
              <li key={blocker}>{blocker}</li>
            ))}
          </ul>
        ) : (
          <p>No blocking action is currently reported.</p>
        )}
      </section>
    </section>
  );
}

export function TemporaryPlanningMode({
  deletePreview,
  lifecycleError,
  lifecycleBusy,
  feePlanningAvailable,
  onOpenMatrixEditor,
  onOpenFeeEvaluation,
  onStartPromotion,
  onActivateProject,
  onCloseProject,
  onDeleteTemporaryProject,
  promotionMessage,
  lifecycleActions,
  outputStatusSummary,
  projectIdentity,
  projectReference,
}: {
  deletePreview: TemporaryProjectDeletePreview | null;
  lifecycleError: string | null;
  lifecycleBusy: boolean;
  feePlanningAvailable: boolean;
  onOpenMatrixEditor: () => void;
  onOpenFeeEvaluation: () => void;
  onStartPromotion: () => void;
  onActivateProject: (reason: string) => void;
  onCloseProject: (reasonCategory: ProjectCloseReasonCategory, note: string) => void;
  onDeleteTemporaryProject: () => void;
  promotionMessage: string | null;
  lifecycleActions: WorkbenchLifecycleActionsViewModel;
  outputStatusSummary: ProjectOutputStatusSummary | null;
  projectIdentity: string;
  projectReference: string | null;
}): ReactElement {
  return (
    <section className="runtime-console-mode-surface" aria-label="Temporary planning">
      <div className="runtime-console-mode-heading">
        <p className="eyebrow">Temporary Planning</p>
        <h3>Shape the request before formal registration</h3>
        <p>
          This project has no registered LTR Number yet. Matrix and Fee planning tools are
          available for feasibility, duration, and cost estimation. Official package actions require LTR registration.
        </p>
      </div>
      <div className="runtime-console-planning-actions">
        <article>
          <strong>Matrix planning</strong>
          <p>Review or draft the testing map that will become the execution authority later.</p>
          <button type="button" onClick={onOpenMatrixEditor}>
            Matrix planning
          </button>
        </article>
        <article>
          <strong>Fee expectation</strong>
          <p>
            {feePlanningAvailable
              ? "Open Fee Evaluation for pre-DL estimation from the available Matrix draft."
              : "Create or import a Matrix draft before opening Fee Evaluation for pre-DL estimation."}
          </p>
          <button
            type="button"
            disabled={!feePlanningAvailable}
            onClick={onOpenFeeEvaluation}
          >
            Open Fee Evaluation
          </button>
        </article>
        <article>
          <strong>Formal registration</strong>
          <p>
            Keep this temporary project intact when it is ready to enter the LTR workflow.
          </p>
          <button type="button" onClick={onStartPromotion}>
            Convert to Formal Project
          </button>
          {promotionMessage ? (
            <p className="runtime-console-inline-warning">{promotionMessage}</p>
          ) : null}
        </article>
      </div>
      <ProjectLifecycleManagementPanel
        allowDelete
        deletePreview={deletePreview}
        lifecycleActions={lifecycleActions}
        lifecycleBusy={lifecycleBusy}
        lifecycleError={lifecycleError}
        outputStatusSummary={outputStatusSummary}
        onDeleteTemporaryProject={onDeleteTemporaryProject}
        onActivateProject={onActivateProject}
        onCloseProject={onCloseProject}
        projectIdentity={projectIdentity}
        projectReference={projectReference}
      />
    </section>
  );
}

export function ProjectLifecycleManagementPanel({
  compactBottom = false,
  closeActionHost = null,
  lifecycleActions,
  lifecycleBusy,
  lifecycleError,
  outputStatusSummary,
  onActivateProject,
  onCloseProject,
  projectIdentity,
  projectReference,
}: {
  allowDelete: boolean;
  compactBottom?: boolean;
  closeActionHost?: HTMLElement | null;
  deletePreview: TemporaryProjectDeletePreview | null;
  lifecycleActions: WorkbenchLifecycleActionsViewModel;
  lifecycleBusy: boolean;
  lifecycleError: string | null;
  outputStatusSummary: ProjectOutputStatusSummary | null;
  onDeleteTemporaryProject: () => void;
  onActivateProject: (reason: string) => void;
  onCloseProject: (reasonCategory: ProjectCloseReasonCategory, note: string) => void;
  projectIdentity: string;
  projectReference: string | null;
}): ReactElement | null {
  if (!lifecycleActions.canActivate && !lifecycleActions.canClose && !lifecycleError) {
    return null;
  }

  const closeConfirmation = (
    <ProjectWorkbenchCloseConfirmation
      key={lifecycleActions.projectRecordId}
      compact={compactBottom}
      lifecycleActions={lifecycleActions}
      lifecycleBusy={lifecycleBusy}
      onCloseProject={onCloseProject}
      outputStatusSummary={outputStatusSummary}
      projectIdentity={projectIdentity}
      projectReference={projectReference}
    />
  );
  const showInlinePanel = lifecycleActions.canActivate || lifecycleError || !closeActionHost;

  return <>
    {closeActionHost && lifecycleActions.canClose ? createPortal(
      <div className="runtime-console-topbar-close">{closeConfirmation}</div>, closeActionHost
    ) : null}
    {showInlinePanel ? (
    <section
      className={`runtime-console-lifecycle-management${compactBottom ? " is-compact-bottom" : ""}`}
      aria-label="Project lifecycle"
      aria-busy={lifecycleBusy}
    >
      {lifecycleActions.canActivate ? (
        <div className="runtime-console-lifecycle-actions">
          <ActionButton size="compact" icon="undo" disabled={lifecycleBusy} onClick={() => onActivateProject("")}>
            {lifecycleActions.activateActionLabel}
          </ActionButton>
        </div>
      ) : null}
      {!closeActionHost ? closeConfirmation : null}
      {lifecycleError ? <p className="runtime-console-error" role="alert">{lifecycleError}</p> : null}
    </section>
    ) : null}
  </>;
}

export function RegisteredSetupMode({
  hasCandidateMatrix,
  onOpenMatrixEditor,
}: {
  hasCandidateMatrix: boolean;
  onOpenMatrixEditor: () => void;
}): ReactElement {
  return (
    <section className="runtime-console-mode-surface" aria-label="Matrix authority setup">
      <div className="runtime-console-mode-heading">
        <p className="eyebrow">Registered setup</p>
        <h3>Matrix authority missing</h3>
        <p>
          DL is registered. Edit the Matrix and publish the authority before enabling Test Record,
          Fee Evaluation, Section 2 dates, or package preparation.
        </p>
      </div>
      <div className="runtime-console-setup-focus">
        <strong>{hasCandidateMatrix ? "Candidate Matrix is available" : "No Matrix draft is active"}</strong>
        <p>
          Keep setup focused here: package preparation and step execution appear after an active
          Matrix is confirmed.
        </p>
        <button type="button" onClick={onOpenMatrixEditor}>
          Edit Matrix
        </button>
        <button type="button" onClick={onOpenMatrixEditor}>
          Confirm Matrix authority
        </button>
      </div>
    </section>
  );
}

export function NoMatrixWorkspaceEmptyState({
  projectFolderTasks,
  projectFolderHeaderAction,
  matrixDraft,
  matrixEditorDraft,
  onProjectFolderTaskAction,
  onProjectFolderTaskConfirm,
  onProjectFolderTaskCancel,
  readonlyReason,
  loading,
  error,
  ltrInformation,
}: {
  projectFolderTasks: ProjectFolderTaskRow[];
  projectFolderHeaderAction: ProjectFolderHeaderAction;
  matrixDraft: ProjectTestPlanDraft | null;
  matrixEditorDraft: MatrixEditorSessionDraft | null;
  onProjectFolderTaskAction?: (actionTarget: ProjectFolderTaskActionTarget) => void;
  onProjectFolderTaskConfirm?: (operation: PublicFolderWorkflowOperationType, approveUpdates?: boolean) => void;
  onProjectFolderTaskCancel?: (operation: PublicFolderWorkflowOperationType) => void;
  readonlyReason?: string;
  loading: boolean;
  error: string | null;
  ltrInformation?: ReactElement;
}): ReactElement {
  const hasDraftSteps = matrixDraft?.payload.groups?.some(group => group.steps?.length);
  return (
    <section className="wb-content" aria-label="No active Matrix workspace">
      {error ? (
        <p className="wb-plan-message" role="alert">{error}</p>
      ) : loading ? (
        <p className="wb-plan-message" role="status">Loading Matrix…</p>
      ) : matrixEditorDraft || hasDraftSteps ? (
        <DraftMatrixPreview
          key={matrixEditorDraft ? "editor" : matrixDraft?.draft_id}
          matrixDraft={matrixDraft}
          editorDraft={matrixEditorDraft}
        />
      ) : (
        <div className="wb-empty-matrix">
          <h3><UiIcon name="grid" />No confirmed Matrix</h3>
          {!readonlyReason && <p>Open Matrix Editor to import or create the test plan.</p>}
          <details>
            <summary>Starter example (unsaved)</summary>
            <DraftMatrixPreview matrixDraft={null} />
          </details>
        </div>
      )}
      <div className="wb-management">
        <ProjectFolderActionsSurface
          tasks={projectFolderTasks}
          headerAction={projectFolderHeaderAction}
          onTaskAction={onProjectFolderTaskAction}
          onTaskConfirm={onProjectFolderTaskConfirm}
          onTaskCancel={onProjectFolderTaskCancel}
          readonlyReason={readonlyReason}
        />
        {ltrInformation}
      </div>
    </section>
  );
}

function DraftMatrixPreview({ matrixDraft, editorDraft }: {
  matrixDraft: ProjectTestPlanDraft | null;
  editorDraft?: MatrixEditorSessionDraft | null;
}) {
  const isDraft = Boolean(matrixDraft || editorDraft);
  const preview = useMemo(() => editorDraft
    ? buildEditorDraftPreview(editorDraft)
    : buildNoMatrixDraftPreview(matrixDraft), [editorDraft, matrixDraft]);
  const [reference, setReference] = useState<string | null>(null);
  const selected = findNoMatrixDraftPreviewToken(preview, reference);
  return (
    <div className="wb-draft" onKeyDown={event => {
      if (event.key === "Escape") setReference(null);
    }}>
      {isDraft && <div className="wb-draft-heading">
        <h3><UiIcon name="grid" />Draft preview</h3>
        <span>Unconfirmed plan · Steps are available for preview only.</span>
      </div>}
      {selected && (
        <dl className="wb-draft-info" aria-label="Draft step details" aria-live="polite">
          <div><dt>Group {selected.groupLabel} · Step {selected.rawToken}</dt><dd>{selected.row.testItem}</dd></div>
          <div><dt>Method</dt><dd>{selected.row.method}</dd></div>
          <div><dt>Condition</dt><dd>{selected.row.condition}</dd></div>
          <div><dt>{selected.stepDetails ? "Row requirement" : "Requirement"}</dt><dd>{selected.row.requirement}</dd></div>
          {selected.stepDetails && <div><dt>Step overrides</dt><dd>{selected.stepDetails}</dd></div>}
        </dl>
      )}
      <div className="wb-draft-scroll" role="region" tabIndex={0}
        aria-label={isDraft ? "Draft Matrix" : "Starter Matrix example"}>
        <table>
          <thead>
            <tr>
              <th scope="col">Test item</th>
              <th scope="col">Section</th>
              <th scope="col">Method</th>
              <th scope="col">Condition</th>
              <th scope="col">Requirement</th>
              <th scope="col">Day</th>
              {preview.groupColumns.map(group => <th scope="col" key={group.key}>{group.label}</th>)}
            </tr>
          </thead>
          <tbody>
            {preview.rows.map((row, index) => (
              <tr key={row.key}>
                <th scope="row"><span className="wb-draft-index">{index + 1}</span>{row.testItem}</th>
                <td>{row.section}</td>
                <td>{row.method}</td>
                <td>{row.condition}</td>
                <td>{row.requirement}</td>
                <td>{row.day}</td>
                {preview.groupColumns.map(group => {
                  const token = row.tokensByGroupKey[group.key];
                  return (
                    <td className="wb-draft-cell" key={group.key}>
                      {isDraft && token ? (
                        <button type="button"
                          aria-label={`Preview Group ${group.label} · Step ${token.rawToken} · ${row.testItem}`}
                          aria-expanded={selected?.tokenReference === token.tokenReference}
                          aria-description={token.stepDetails ? "Includes step overrides" : undefined}
                          onClick={() => setReference(current => current === token.tokenReference ? null : token.tokenReference)}
                        >
                          {token.rawToken}
                          {token.stepDetails && <UiIcon name="edit" />}
                        </button>
                      ) : token?.rawToken}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function buildNoMatrixDraftPreview(
  matrixDraft: ProjectTestPlanDraft | null
): {
  groupColumns: NoMatrixDraftPreviewGroupColumn[];
  rows: NoMatrixDraftPreviewRow[];
} {
  const groups = matrixDraft?.payload.groups ?? [];
  if (groups.length === 0 || !groups.some((group) => (group.steps ?? []).length > 0)) {
    return buildStarterNoMatrixDraftPreview();
  }

  const groupColumns = groups.map((group, index) =>
    toNoMatrixPreviewGroupColumn(group, index)
  );
  const rowsByKey = new Map<string, NoMatrixDraftPreviewRow>();
  groups.forEach((group, groupIndex) => {
    const groupColumn = groupColumns[groupIndex];
    (group.steps ?? []).forEach((step, stepIndex) => {
      const row = toNoMatrixDraftRow(step, stepIndex);
      // Repeated draft steps in a single group must not overwrite one another.
      const key = row.key;
      let occurrence = 1;
      while (rowsByKey.get(row.key)?.tokensByGroupKey[groupColumn.key]) {
        row.key = `${key}#${++occurrence}`;
      }
      const existing = rowsByKey.get(row.key) ?? row;
      const rawToken = normalizeNoMatrixToken(step, stepIndex);
      existing.tokensByGroupKey[groupColumn.key] = {
        groupKey: groupColumn.key,
        groupLabel: groupColumn.label,
        rawToken,
        tokenReference: `${row.key}:${groupColumn.key}:${rawToken}`,
      };
      rowsByKey.set(row.key, existing);
    });
  });
  const rows = Array.from(rowsByKey.values());
  return rows.length > 0 ? { groupColumns, rows } : buildStarterNoMatrixDraftPreview();
}

function buildStarterNoMatrixDraftPreview(): {
  groupColumns: NoMatrixDraftPreviewGroupColumn[];
  rows: NoMatrixDraftPreviewRow[];
} {
  const [starter] = buildInitialMatrixRows();
  return {
    groupColumns: [{ key: "group-1", label: "1" }],
    rows: [{
      key: starter.id,
      testItem: starter.item,
      section: starter.section,
      method: starter.method,
      condition: starter.condition,
      requirement: starter.requirement,
      day: starter.dayExpression,
      tokensByGroupKey: {
        "group-1": {
          groupKey: "group-1",
          groupLabel: "1",
          rawToken: starter.groups["group-1"],
          tokenReference: starter.id,
        },
      },
    }],
  };
}

function toNoMatrixDraftRow(
  step: ProjectTestPlanDraftStep,
  stepIndex: number
): NoMatrixDraftPreviewRow {
  const testItem = normalizeNoMatrixCell(step.test_item ?? step.step_label, "Untitled test");
  const method = normalizeNoMatrixCell(step.method_summary ?? step.reference_standard, "-");
  const condition = normalizeNoMatrixCell(step.condition_summary, "-");
  const requirement = normalizeNoMatrixCell(step.judgement_criteria, "-");
  const day = normalizeNoMatrixCell(
    step.duration_hint ??
      step.estimated_duration_hint ??
      step.duration_days?.toString() ??
      step.estimated_duration_days?.toString(),
    ""
  );
  return {
    key: JSON.stringify([
      testItem,
      step.source_section ?? "",
      method,
      condition,
      requirement,
      day,
      step.sequence?.toString() ?? stepIndex.toString(),
    ]),
    testItem,
    section: normalizeNoMatrixCell(step.source_section, ""),
    method,
    condition,
    requirement,
    day,
    tokensByGroupKey: {},
  };
}

function toNoMatrixPreviewGroupColumn(
  group: ProjectTestPlanDraftGroup,
  index: number
): NoMatrixDraftPreviewGroupColumn {
  const fallback = `${index + 1}`;
  const label = (group.group_label ?? group.group_key ?? "").trim();
  const withoutPrefix = label.replace(/^group[\s_-]*/i, "").trim();
  return {
    key: `${group.group_key?.trim() || "group"}:${index}`,
    label: withoutPrefix || fallback,
  };
}

function normalizeNoMatrixToken(step: ProjectTestPlanDraftStep, stepIndex: number): string {
  return (
    step.raw_token?.trim() ||
    step.sequence?.toString() ||
    `${stepIndex + 1}`
  );
}

function normalizeNoMatrixCell(
  value: string | number | null | undefined,
  fallback: string
): string {
  const text = value === null || value === undefined ? "" : `${value}`.trim();
  return text || fallback;
}

function findNoMatrixDraftPreviewToken(
  draftPreview: {
    groupColumns: NoMatrixDraftPreviewGroupColumn[];
    rows: NoMatrixDraftPreviewRow[];
  },
  tokenReference: string | null
): { row: NoMatrixDraftPreviewRow } & NoMatrixDraftPreviewToken | null {
  if (!tokenReference) {
    return null;
  }
  for (const row of draftPreview.rows) {
    for (const group of draftPreview.groupColumns) {
      const token = row.tokensByGroupKey[group.key];
      if (token?.tokenReference === tokenReference) {
        return { ...token, row };
      }
    }
  }
  return null;
}

export function PackagePreparationMode({
  projectFolderTasks,
  currentProjectFolderTaskKey,
  selectedProjectFolderTaskKey,
  onSelectProjectFolderTask,
  onProjectFolderTaskAction,
  onProjectFolderTaskConfirm,
  onProjectFolderTaskCancel,

  requestMaterialPreview,
  requestMaterialError,
  requestMaterialLoading,
  requiredFormsPreview,
  requiredFormsError,
  requiredFormsLoading,
  publicDriveUploadPreview,
  publicDriveUploadError,
  publicDriveUploadLoading,
}: {
  projectFolderTasks: ProjectFolderTaskRow[];
  currentProjectFolderTaskKey: ProjectFolderTaskKey;
  selectedProjectFolderTaskKey: ProjectFolderTaskKey;
  onSelectProjectFolderTask: (taskKey: ProjectFolderTaskKey) => void;
  onProjectFolderTaskAction: (actionTarget: ProjectFolderTaskActionTarget) => void;
  onProjectFolderTaskConfirm?: (operation: PublicFolderWorkflowOperationType, approveUpdates?: boolean) => void;
  onProjectFolderTaskCancel?: (operation: PublicFolderWorkflowOperationType) => void;

  requestMaterialPreview: ProjectRuntimeConsoleModel["requestMaterialPreview"];
  requestMaterialError: string | null;
  requestMaterialLoading: boolean;
  requiredFormsPreview: ProjectRuntimeConsoleModel["requiredFormsPreview"];
  requiredFormsError: string | null;
  requiredFormsLoading: boolean;
  publicDriveUploadPreview: ProjectRuntimeConsoleModel["publicDriveUploadPreview"];
  publicDriveUploadError: string | null;
  publicDriveUploadLoading: boolean;
}): ReactElement {
  return (
    <section className="runtime-console-mode-stack" aria-label="Project Folder preparation">
      <ProjectFolderTaskList
        tasks={projectFolderTasks}
        currentTaskKey={currentProjectFolderTaskKey}
        selectedTaskKey={selectedProjectFolderTaskKey}
        onSelectTask={onSelectProjectFolderTask}
        onTaskAction={onProjectFolderTaskAction}
        onTaskConfirm={onProjectFolderTaskConfirm}
        onTaskCancel={onProjectFolderTaskCancel}

        requestMaterialPreview={requestMaterialPreview}
        requestMaterialError={requestMaterialError}
        requestMaterialLoading={requestMaterialLoading}
        requiredFormsPreview={requiredFormsPreview}
        requiredFormsError={requiredFormsError}
        requiredFormsLoading={requiredFormsLoading}
        publicDriveUploadPreview={publicDriveUploadPreview}
        publicDriveUploadError={publicDriveUploadError}
        publicDriveUploadLoading={publicDriveUploadLoading}
      />
    </section>
  );
}

function RuntimeSetupItem({ item }: { item: SetupMaterialItem }): ReactElement {
  return (
    <article className="runtime-console-readiness-item">
      <span className={`runtime-console-state-dot runtime-console-state-${item.status}`} />
      <div>
        <strong>{item.title}</strong>
        <p>{item.value}</p>
      </div>
    </article>
  );
}

function getNextActionHandler(
  actionTarget: string | null | undefined,
  onOpenMatrixEditor: () => void,
  onOpenFeeEvaluation: () => void,
  onRefreshPackagePreview: () => void,
  onCollectRequestMaterial: () => Promise<void>,
  onRefreshOfficialFolderCheck: () => Promise<void>,
  onRepairOfficialFolderStructure: () => Promise<void>,
  onRefreshPublicDriveUploadPreview: () => Promise<void>,
  onUploadPublicDriveProjectFolder: () => Promise<void>,
  onOpenSettings: () => void
): (() => void) | null {
  if (actionTarget === "matrix") {
    return onOpenMatrixEditor;
  }
  if (actionTarget === "fee") {
    return onOpenFeeEvaluation;
  }
  if (actionTarget === "package") {
    return onRefreshPackagePreview;
  }
  if (actionTarget === "request_material") {
    return () => void onCollectRequestMaterial();
  }
  if (actionTarget === "official_folder_refresh") {
    return () => void onRefreshOfficialFolderCheck();
  }
  if (actionTarget === "official_folder_repair") {
    return () => void onRepairOfficialFolderStructure();
  }
  if (actionTarget === "public_drive_refresh") {
    return () => void onRefreshPublicDriveUploadPreview();
  }
  if (actionTarget === "public_drive_upload") {
    return () => void onUploadPublicDriveProjectFolder();
  }
  if (actionTarget === "settings") {
    return onOpenSettings;
  }
  return null;
}
