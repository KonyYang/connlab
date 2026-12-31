import { PageBack } from "../../components/layout/PageBack";
import { importPlanningMatrix } from '../tools/preparePlanningImport';
import { loadPlanningSeed, savePlanningDraft, suggestPlanningMethods, planningExportApis } from "../../api/toolsPlanning";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type MouseEvent, type ReactElement } from "react";
import { createPortal } from "react-dom";
import { useTopBarActionsRoot } from "../../components/layout/TopBarActionsContext";
import { useMatrixEditorContext } from "./useMatrixEditorContext";
import { buildProjectIdentityLine, deriveProjectReference } from "../projectIdentity";
import {
  deriveProjectLifecycleReadonlyView,
  deriveReadonlyApiErrorMessage,
} from "../project-lifecycle/projectLifecycleReadonlyModel";
import {
  ApiRequestError,
  confirmMatrixEditorSession,
  createMatrixRevisionDraft,
  fetchMatrixEditorSession,
  fetchProjectSchedule,
  generateMatrixEditorTestRecordDraftDownload,
  generateMatrixEditorTestStatusDraftDownload,
  previewMatrixEditorTestRecordPublication,
  publishMatrixEditorTestRecord,
  isProjectLifecycleReadonlyErrorDetail,
  type MatrixEditorTestRecordPublicationPreview,
  type MatrixEditorSessionDraft,
  type MatrixEditorSessionDurationAuthority,
  type MatrixEditorSessionSeed,
  type MatrixEditorSessionConfirmResponse,
  type MatrixTestPointOverride,
  type MatrixTestPointProfile,
  type MatrixPreviewResponse,
  type ProjectScheduleWorkspace,
} from "../../api/client";
import { MatrixSchedulePlanningCard } from "./MatrixSchedulePlanningCard";
import { MatrixEditorXlsxExportButton } from "./MatrixEditorXlsxExportButton";
import {
  buildMatrixEditorXlsxExportRequest,
  getMatrixEditorXlsxExportDisabledReason,
} from "./matrixEditorXlsxExportProjection";
import { useMatrixEditorXlsxExport } from "./useMatrixEditorXlsxExport";
import { MatrixImportSourceCandidatePicker } from "./MatrixImportSourceCandidatePicker";
import { useMatrixMethodVersionSync } from "./useMatrixMethodVersionSync";
import { MatrixImportStandardVersionChoiceDialog } from "./MatrixImportStandardVersionChoiceDialog";
import { MatrixImportDialog } from "./MatrixImportDialog";
import { useMatrixImportWorkflow } from "./useMatrixImportWorkflow";
import {
  buildSessionDraftSaveRequest,
  useMatrixDraftPersistence,
  type MatrixDraftSaveState,
} from "./useMatrixDraftPersistence";
import {
  MatrixTestPointsEditor,
  matrixTestPointsValidation,
} from "../contact-measurement-plan/MatrixTestPointsEditor";
import { MatrixAutoGrowTextarea } from "./MatrixAutoGrowTextarea";
import { MatrixGridRows } from "./MatrixGridRows";
import { MatrixStepWorkspace } from "./MatrixStepWorkspace";
import { LlcrCrRecordDownloadAction } from "./LlcrCrRecordDownloadAction";
import {
  calculateMatrixSchedule,
  emptySchedulePlan,
  formatPlanningDays,
  type MatrixSchedulePlan,
} from "./matrixSchedulePlanning";
import {
  buildAuthorityComparableSignatureFromDraft,
  buildAuthorityComparableSignatureFromDraftPayload,
  buildDraftSavePayload,
  buildEmptyRow,
  buildInitialGroupColumns,
  buildInitialMatrixRows,
  buildInvalidSelectedSampleGroupIds,
  buildMatrixEditorTestRecordDraftRequest,
  buildMatrixFromSessionSeedDraft,
  buildSessionDraftFromProjectMatrixDraft,
  cloneGroups,
  cloneRows,
  normalizeGroupName,
  schedulePlanFromProjectMatrixDraft,
  schedulePlanFromSeed,
  type EditableMatrixRow,
  type GroupColumn,
} from "./matrixEditorDraftModel";
import {
  allocateManualGroupIdentity,
  findDuplicateMatrixGroupKeys,
} from "./matrixGroupIdentity";
import {
  buildPreviewStepNoteLookup,
  buildSelectedGroupStepPreviewRows,
  buildStepTextOverrides,
  extractMarkerKey,
  formatConciseItemSectionNote,
  parseStepTokens,
  remapStepCell,
  replaceItemSectionNoteSection,
  restoreStepTextOverrides,
  stripLeadingMarkerPrefix,
  type StepCellEdit,
  type StepOutputOverride,
} from "./matrixStepWorkspaceModel";
import { ActionBar, ActionButton } from "../../components/common/Actions";
import { matrixImpact, type MatrixImpact } from "../../api/matrixDefinition";
import { MatrixRevisionReview } from "./MatrixRevisionReview";
import { MatrixConditionDecision, readConditionChange, type ConditionAction, type ConditionChange } from "./MatrixConditionDecision";
import "../../workbench.css";
import "./matrixEditor.css";

type MatrixEditorWorkspaceProps = {
  standalone?: boolean;
  onEvaluateFees?: () => void;
  onNewPlanningMatrix?: () => void;
  projectId: string;
  onBackToWorkbench: () => void;
  onOpenContactMeasurementSetup?: () => void;
};

type MatrixSnapshot = {
  rows: EditableMatrixRow[];
  groups: GroupColumn[];
  schedulePlan: MatrixSchedulePlan;
};

type MatrixPublishState = "idle" | "loading" | "success" | "error";
type MatrixTestRecordState = "idle" | "loading" | "success" | "error";
type MatrixPublishMode = "first_authority" | "revision_authority";
type MatrixRevisionDraftActionState = "idle" | "opening" | "error";

const MVP_REVISION_CONFIRMED_BY = "connlab-operator";

const AUTO_SAVE_STATUS_COPY: Record<MatrixDraftSaveState, string> = {
  idle: "",
  dirty: "",
  saving: "",
  saved: "",
  error: "Save failed. Retry before confirming.",
};

type MatrixContextMenu =
  | { kind: "row"; rowIndex: number; x: number; y: number }
  | { kind: "group"; groupId: string; x: number; y: number };

function parseRequestError(error: unknown, fallback: string): string {
  const detail =
    error && typeof error === "object" && "detail" in error
      ? (error as { detail: unknown }).detail
      : null;
  if (
    isProjectLifecycleReadonlyErrorDetail(detail)
  ) {
    return deriveReadonlyApiErrorMessage(detail);
  }
  if (error instanceof Error && error.message.trim().length > 0) {
    return error.message;
  }
  return fallback;
}

function triggerBlobDownload(blob: Blob, fileName: string): void {
  const url = window.URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = fileName;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.URL.revokeObjectURL(url);
}

function testRecordDraftFileName(projectReference: string, projectId: string): string {
  const preferred = projectReference.trim() || projectId;
  const safeReference = preferred.replace(/[<>:"/\\|?*\u0000-\u001F]/g, "_").trim();
  return `${safeReference || "ConnLab"} Test Record draft.docx`;
}

function contactRecordType(testItem: string): "LLCR" | "CR" | null {
  const normalized = testItem.toUpperCase().replace(/[^A-Z0-9]+/g, " ").trim();
  if (normalized.includes("LLCR") || (normalized.includes("CONTACT RESISTANCE") && normalized.includes("LOW LEVEL"))) return "LLCR";
  if (normalized === "CR" || normalized.startsWith("CR ") || normalized.includes("CONTACT RESISTANCE")) return "CR";
  return null;
}

export function MatrixEditorWorkspace(props: MatrixEditorWorkspaceProps): ReactElement {
  return <MatrixEditorSession key={JSON.stringify([props.projectId, !!props.standalone])} {...props} />;
}

function MatrixEditorSession({
  standalone = false,
  onEvaluateFees,
  onNewPlanningMatrix,
  projectId,
  onBackToWorkbench,
}: MatrixEditorWorkspaceProps): ReactElement {
  const topBarActionsRoot = useTopBarActionsRoot();
  const model = useMatrixEditorContext(projectId, standalone);
  const lifecycleReadonlyView = deriveProjectLifecycleReadonlyView(model.lifecycle);
  const isLifecycleReadonly = lifecycleReadonlyView.readonly;
  const [editableRows, setEditableRows] = useState<EditableMatrixRow[]>(() => buildInitialMatrixRows());
  const [groupColumns, setGroupColumns] = useState<GroupColumn[]>(() => buildInitialGroupColumns());
  const [selectedRowId, setSelectedRowId] = useState<string | null>(null);
  const [selectedGroupId, setSelectedGroupId] = useState<string | null>(null);
  // Removed columns may still have keyed overrides. Never recycle their identities in this session.
  const retiredGroups = useRef<Pick<GroupColumn, "id" | "groupKey">[]>([]);
  const [, setLastMessage] = useState<string>("");
  const [, setUndoStack] = useState<MatrixSnapshot[]>([]);
  const [contextMenu, setContextMenu] = useState<MatrixContextMenu | null>(null);
  const [stepOutputOverrides, setStepOutputOverrides] = useState<Record<string, StepOutputOverride>>({});
  const stepCellEdit = useRef<StepCellEdit | null>(null);
  const [sampleValues, setSampleValues] = useState<Record<string, string>>({ "group-1": "" });
  const [sampleMergeNotes, setSampleMergeNotes] = useState<Record<string, string>>({});
  const [schedulePlan, setSchedulePlan] = useState<MatrixSchedulePlan>(() => emptySchedulePlan());
  const [scheduleWorkspace, setScheduleWorkspace] = useState<ProjectScheduleWorkspace | null>(null);
  const [scheduleMessage, setScheduleMessage] = useState("");
  const [showSelectedGroupsOnly, setShowSelectedGroupsOnly] = useState(false);
  const editorSurfaceRef = useRef<HTMLElement>(null);
  const editorScrollRef = useRef<HTMLDivElement>(null);
  const gridScrollRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const scroll = editorScrollRef.current;
    const grid = gridScrollRef.current;
    if (!scroll || !grid) return;
    // The table also scrolls horizontally. Keep its header aligned to the
    // vertical editor viewport without creating a second vertical scrollbar.
    const positionHeader = () => {
      const offset = scroll.getBoundingClientRect().top - grid.getBoundingClientRect().top;
      grid.style.setProperty("--matrix-header-offset", Math.max(0, offset) + "px");
    };
    positionHeader();
    scroll.addEventListener("scroll", positionHeader, {passive: true});
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(positionHeader);
    observer?.observe(scroll);
    observer?.observe(grid);
    if (editorSurfaceRef.current) observer?.observe(editorSurfaceRef.current);
    return () => {
      scroll.removeEventListener("scroll", positionHeader);
      observer?.disconnect();
    };
  });
  const [errorFocusLabel, setErrorFocusLabel] = useState<string | null>(null);
  useLayoutEffect(() => {
    if (!errorFocusLabel) return;
    const target = Array.from(editorSurfaceRef.current?.querySelectorAll<HTMLElement>("[id]") ?? [])
      .find((element) => element.id === errorFocusLabel);
    target?.focus();
    target?.scrollIntoView?.({ block: "center", inline: "center" });
    setErrorFocusLabel(null);
  }, [errorFocusLabel, showSelectedGroupsOnly]);
  const [draftLoading, setDraftLoading] = useState(false);
  const [sessionReloadGeneration, setSessionReloadGeneration] = useState(0);
  const [revisionDraftActionState, setRevisionDraftActionState] =
    useState<MatrixRevisionDraftActionState>("idle");
  const [revisionDraftActionMessage, setRevisionDraftActionMessage] = useState<string | null>(null);
  const [confirmActiveState, setConfirmActiveState] = useState<MatrixPublishState>("idle");
  const confirming = confirmActiveState === "loading";
  const editReadOnly = isLifecycleReadonly || confirming;
  // The POST may outlive this editor. Only the session that submitted may recover or navigate.
  const submitting = useRef(false);
  useLayoutEffect(() => () => { submitting.current = false; }, []);
  const [confirmActiveMessage, setConfirmActiveMessage] = useState<string>("");
  const [testRecordState, setTestRecordState] = useState<MatrixTestRecordState>("idle");
  const [testRecordMessage, setTestRecordMessage] = useState<string>("");
  const [testRecordConfirmation, setTestRecordConfirmation] =
    useState<MatrixEditorTestRecordPublicationPreview | null>(null);
  const [testStatusState, setTestStatusState] = useState<MatrixTestRecordState>("idle");
  const [testStatusMessage, setTestStatusMessage] = useState<string>("");
  const [activeAuthorityConfirmed, setActiveAuthorityConfirmed] = useState(false);
  const [activeAuthorityBaselineSignature, setActiveAuthorityBaselineSignature] = useState<string | null>(null);
  const [durationAuthorities, setDurationAuthorities] =
    useState<MatrixEditorSessionDurationAuthority[]>([]);
  const [pointProfile, setPointProfile] = useState<MatrixTestPointProfile | null>(null);
  const [pointOverrides, setPointOverrides] = useState<MatrixTestPointOverride[]>([]);
  const [pointProfileWarning, setPointProfileWarning] = useState<string | null>(null);
  const hasCrMatrixStep = useMemo(() => groupColumns.some((group) => group.isSelected &&
    editableRows.some((row) => !row.isSampleRow && contactRecordType(row.item) === "CR" &&
      parseStepTokens(row.groups[group.id] ?? "").tokens.length > 0)),
  [groupColumns, editableRows]);
  const pointValidation = useMemo(() => matrixTestPointsValidation(
    pointProfile, pointOverrides, hasCrMatrixStep,
  ), [pointProfile, pointOverrides, hasCrMatrixStep]);
  const [sourceUnavailableMessage, setSourceUnavailableMessage] = useState<string | null>(null);
  const revisionDraftReloadPendingRef = useRef(false);

  const currentSavePayload = useMemo(() => buildDraftSavePayload(
    editableRows,
    groupColumns,
    sampleValues,
    schedulePlan,
    durationAuthorities,
    buildStepTextOverrides(editableRows, groupColumns, stepOutputOverrides),
    pointProfile,
    pointOverrides,
  ), [editableRows, groupColumns, sampleValues, schedulePlan, durationAuthorities, stepOutputOverrides, pointProfile, pointOverrides]);
  const currentSaveSignature = useMemo(
    () => buildAuthorityComparableSignatureFromDraftPayload(currentSavePayload),
    [currentSavePayload]
  );
  const groupIdentityConflicts = useMemo(
    () => findDuplicateMatrixGroupKeys(groupColumns),
    [groupColumns]
  );
  const hasGroupIdentityError = groupIdentityConflicts.duplicateKeys.length > 0;
  const groupIdentityErrorMessage = hasGroupIdentityError
    ? `Matrix group identity conflict: ${groupIdentityConflicts.duplicateKeys.join(", ")}. Reimport the Matrix or repair the affected draft before continuing.`
    : "";

  const applyDraftSnapshotToEditor = (
    draft: MatrixEditorSessionDraft,
    sourcePreview: MatrixPreviewResponse | null = null,
    nextSchedulePlan: MatrixSchedulePlan = emptySchedulePlan(),
    displaySchedulePlan: MatrixSchedulePlan = nextSchedulePlan,
  ): string => {
    const mapped = buildMatrixFromSessionSeedDraft(draft, sourcePreview);
    const nextGroups = mapped.groups.length > 0 ? mapped.groups : buildInitialGroupColumns();
    const nextRows = mapped.rows;
    const nextSamples = mapped.samples;
    const nextStepOverrides = restoreStepTextOverrides(draft.step_text_overrides ?? [], nextRows, nextGroups);
    setGroupColumns(nextGroups);
    setEditableRows(nextRows);
    setSampleValues(nextSamples);
    setDurationAuthorities(draft.duration_authorities ?? []);
    setPointProfile(draft.point_profile ?? null);
    setPointOverrides(draft.point_overrides ?? []);
    setStepOutputOverrides(nextStepOverrides);
    stepCellEdit.current = null;
    setSampleMergeNotes({});
    setSchedulePlan(displaySchedulePlan);
    setSelectedGroupId(nextGroups[0]?.id ?? null);
    setSelectedRowId(null);
    const baselinePayload = buildDraftSavePayload(
      nextRows,
      nextGroups,
      nextSamples,
      nextSchedulePlan,
      draft.duration_authorities ?? [],
      buildStepTextOverrides(nextRows, nextGroups, nextStepOverrides),
      draft.point_profile ?? null,
      draft.point_overrides ?? [],
    );
    setActiveAuthorityConfirmed(false);
    setConfirmActiveState("idle");
    setConfirmActiveMessage("");
    return buildAuthorityComparableSignatureFromDraftPayload(baselinePayload);
  };

  const matrixImport = useMatrixImportWorkflow({
    standaloneImport: standalone ? importPlanningMatrix : undefined,
    projectId,
    readonlyMessage: confirming ? "Confirming matrix..." : isLifecycleReadonly ? lifecycleReadonlyView.message : null,
    onCommitted: ({ response }) => {
      if (submitting.current) return;
      const importedSchedulePlan = schedulePlanFromProjectMatrixDraft(response.project_matrix_draft);
      const displaySchedulePlan = schedulePlanWithMissingDatesFrom(schedulePlan, importedSchedulePlan);
      if (!activeConfirmedMatrixId && !savedEditorDraftId && !hasUnsavedChanges) {
        displaySchedulePlan.postTestBufferDays = importedSchedulePlan.postTestBufferDays;
      }
      const baselineSignature = applyDraftSnapshotToEditor(
        buildSessionDraftFromProjectMatrixDraft(response.project_matrix_draft),
        null,
        importedSchedulePlan,
        displaySchedulePlan,
      );
      draftPersistence.acceptImportedDraft(response, baselineSignature);
    },
  });
  const {
    dialog: importDialog,
    committedPreview: importPreview,
    resetSessionSource: resetImportSessionSource,
    sourcePicker: importSourcePicker,
  } = matrixImport;

  const draftPersistence = useMatrixDraftPersistence({
    saveDraft: standalone ? savePlanningDraft : undefined,
    standalone,
    confirming,
    currentPayload: currentSavePayload,
    currentSignature: currentSaveSignature,
    draftLoading,
    durationAuthorities,
    onBackToWorkbench,
    onError: setConfirmActiveMessage,
    projectId,
    readonlyMessage: isLifecycleReadonly ? lifecycleReadonlyView.message : null,
    saveBlockedReason: groupIdentityErrorMessage || pointValidation || null,
    sourcePreview: importPreview,
  });
  const {
    activeAuthoritySourceImportId,
    activeConfirmedMatrixId,
    activeConfirmedRevision,
    hasCurrentSavedDraft,
    hasUnsavedChanges,
    isCancelling,
    saveState,
    savedEditorDraftId,
    sourceImportId: sessionSourceImportId,
  } = draftPersistence;
  const projection = useMemo(() => buildSessionDraftSaveRequest(
    currentSavePayload, importPreview, activeConfirmedMatrixId, activeConfirmedRevision,
    sessionSourceImportId, draftPersistence.sourceSnapshotId, durationAuthorities,
  ), [currentSavePayload, importPreview, activeConfirmedMatrixId, activeConfirmedRevision,
    sessionSourceImportId, draftPersistence.sourceSnapshotId, durationAuthorities]);
  const [review, setReview] = useState<MatrixImpact | null>(null);
  const [currentPlan, setCurrentPlan] = useState(false);
  const [conditionChange, setConditionChange] = useState<ConditionChange | null>(null);
  const [checking, setChecking] = useState(false);
  const reviewRequest = useRef<AbortController | null>(null);

  useEffect(() => {
    let cancelled = false;
    const loadSessionSeed = async (): Promise<void> => {
      setDraftLoading(true);
      setScheduleWorkspace(null);
      setScheduleMessage("");
      try {
        const seed: MatrixEditorSessionSeed = standalone ? loadPlanningSeed() : await fetchMatrixEditorSession(projectId);
        if (cancelled) {
          return;
        }
        setCurrentPlan(seed.current_plan === true);
        setPointProfileWarning(seed.point_profile_warning ?? null);
        if (seed.editor_draft) {
          const loadedSchedulePlan = schedulePlanFromSeed(seed);
          const loadedSignature = applyDraftSnapshotToEditor(
            seed.editor_draft,
            seed.source_preview_payload ?? null,
            loadedSchedulePlan
          );
          setSchedulePlan(loadedSchedulePlan);
          draftPersistence.hydrateSession({
            baselineSignature: loadedSignature,
            hasEditorDraft: true,
            seed,
          });
          setActiveAuthorityBaselineSignature(
            buildAuthorityComparableSignatureFromDraft(
              seed.point_profile_prefilled_from_legacy
                ? { ...seed.editor_draft, point_profile: null, point_overrides: [] }
                : seed.editor_draft,
              loadedSchedulePlan,
            )
          );
        } else {
          const defaultRows = buildInitialMatrixRows();
          const defaultGroups = buildInitialGroupColumns();
          const defaultSamples: Record<string, string> = { "group-1": "" };
          const defaultSchedulePlan = emptySchedulePlan();
          setEditableRows(defaultRows);
          setGroupColumns(defaultGroups);
          setSampleValues(defaultSamples);
          setSampleMergeNotes({});
          setDurationAuthorities([]);
          setPointProfile(null);
          setPointOverrides([]);
          setStepOutputOverrides({});
          setSchedulePlan(defaultSchedulePlan);
          setSelectedGroupId(defaultGroups[0]?.id ?? null);
          setSelectedRowId(null);
          const defaultSignature = buildAuthorityComparableSignatureFromDraftPayload(
            buildDraftSavePayload(defaultRows, defaultGroups, defaultSamples, defaultSchedulePlan)
          );
          draftPersistence.hydrateSession({
            baselineSignature: defaultSignature,
            hasEditorDraft: false,
            seed,
          });
          setActiveAuthorityBaselineSignature(null);
        }
        resetImportSessionSource(seed.source_preview_payload ?? null);
        setSourceUnavailableMessage(seed.source_unavailable_message ?? null);
        setShowSelectedGroupsOnly(false);
        setConfirmActiveState("idle");
        setConfirmActiveMessage("");
        setActiveAuthorityConfirmed(false);
        try {
          if (standalone) return;
          const schedule = await fetchProjectSchedule(projectId);
          if (cancelled) return;
          setScheduleWorkspace(schedule);
          if (schedule.confirmed_revision && seed.draft_status === "current") {
            const savedPlan = schedulePlanFromSeed(seed);
            const legacyPlan = schedulePlanWithLegacyValues(savedPlan, schedule);
            const filledPlan = schedulePlanWithMissingDatesFrom(savedPlan, legacyPlan);
            if (!sameScheduleFields(savedPlan, filledPlan)) {
              setScheduleMessage(`Previous confirmed schedule dates filled empty Matrix fields (${describeLegacySchedule(legacyPlan)}). Review all four fields before Confirm Matrix.`);
              setSchedulePlan((currentPlan) => sameScheduleFields(currentPlan, savedPlan)
                ? filledPlan
                : currentPlan);
            } else if (!sameScheduleFields(savedPlan, legacyPlan)) {
              setScheduleMessage(`Saved Matrix draft dates differ from the older confirmed schedule (${describeLegacySchedule(legacyPlan)}). Review and edit the Matrix fields before Confirm Matrix replaces those older dates.`);
            }
          } else if (schedule.confirmed_revision) {
            const matrixPlan = seed.editor_draft ? schedulePlanFromSeed(seed) : emptySchedulePlan();
            if (!sameScheduleFields(matrixPlan, schedulePlanWithLegacyValues(matrixPlan, schedule))) {
              setScheduleMessage("Previous confirmed schedule dates are loaded into the Matrix draft. Review them before Confirm Matrix.");
              setSchedulePlan((currentPlan) => sameScheduleFields(currentPlan, matrixPlan)
                ? schedulePlanWithLegacyValues(currentPlan, schedule)
                : currentPlan);
            }
          }
        } catch (scheduleError) {
          if (!cancelled) {
            setScheduleWorkspace(null);
            setScheduleMessage(parseRequestError(scheduleError, "Existing schedule history could not be checked."));
          }
        }
        if (revisionDraftReloadPendingRef.current) {
          revisionDraftReloadPendingRef.current = false;
          if (seed.editor_draft_id) {
            setRevisionDraftActionState("idle");
            setRevisionDraftActionMessage("Editable Matrix draft opened.");
          } else {
            setRevisionDraftActionState("error");
            setRevisionDraftActionMessage("Unable to open an editable Matrix draft. Retry.");
          }
        }
      } catch (error) {
        if (cancelled) {
          return;
        }
        setSourceUnavailableMessage(null);
        setPointProfileWarning(null);
        setActiveAuthorityBaselineSignature(null);
        draftPersistence.clearAfterLoadFailure();
        if (revisionDraftReloadPendingRef.current) {
          revisionDraftReloadPendingRef.current = false;
          setRevisionDraftActionState("error");
          setRevisionDraftActionMessage("Unable to reload the editable Matrix draft. Retry.");
        }
      } finally {
        if (!cancelled) {
          setDraftLoading(false);
        }
      }
    };
    void loadSessionSeed();
    return () => {
      cancelled = true;
    };
  }, [projectId, resetImportSessionSource, sessionReloadGeneration]);

  useLayoutEffect(() => {
    setSampleValues((previous) => {
      const next: Record<string, string> = {};
      groupColumns.forEach((group) => {
        next[group.id] = previous[group.id] ?? "";
      });
      return next;
    });
    setSampleMergeNotes((previous) => {
      const next: Record<string, string> = {};
      groupColumns.forEach((group) => {
        if (previous[group.id]) {
          next[group.id] = previous[group.id];
        }
      });
      return next;
    });
  }, [groupColumns]);

  const projectReference = deriveProjectReference({
    latestLtr: model.latestLtr,
    projectNo: model.project?.project_no,
    projectId: model.project?.project_id ?? projectId,
  });
  const matrixEditorIdentityLine = buildProjectIdentityLine({
    project: model.project,
    latestLtr: model.latestLtr,
    projectId,
  });
  const { emptyGroupIds, duplicateGroupIds, hasGroupNameError, groupNameErrorMessage } = useMemo(() => {
    const normalizedNameMap = new Map<string, string[]>();
    const emptyGroupIds = new Set<string>();
    groupColumns.forEach((group) => {
      const normalized = normalizeGroupName(group.name);
      if (normalized === "") {
        emptyGroupIds.add(group.id);
        return;
      }
      const existing = normalizedNameMap.get(normalized);
      if (existing) {
        existing.push(group.id);
        return;
      }
      normalizedNameMap.set(normalized, [group.id]);
    });
    const duplicateGroupIds = new Set<string>();
    const duplicateNames: string[] = [];
    normalizedNameMap.forEach((groupIds, normalizedName) => {
      if (groupIds.length <= 1) {
        return;
      }
      groupIds.forEach((groupId) => duplicateGroupIds.add(groupId));
      duplicateNames.push(normalizedName.toUpperCase());
    });
    const hasGroupNameError = emptyGroupIds.size > 0 || duplicateGroupIds.size > 0;
    const groupNameErrorMessage =
      duplicateNames.length > 0
        ? `Group names duplicated: ${duplicateNames.join(", ")}`
        : emptyGroupIds.size > 0
          ? "Group name is required"
          : "";
    return { emptyGroupIds, duplicateGroupIds, hasGroupNameError, groupNameErrorMessage };
  }, [groupColumns]);
  const { invalidStepFormatCellKeys, stepCellErrorMessageByKey, groupStepSequenceErrorIds,
    groupStepSequenceErrorMessageById } = useMemo(() => {
    const invalidStepFormatCellKeys = new Set<string>();
    const stepCellErrorMessageByKey = new Map<string, string>();
    const groupStepSequenceErrorIds = new Set<string>();
    const groupStepSequenceErrorMessageById = new Map<string, string>();
    groupColumns.forEach((group) => {
      if (!group.isSelected) {
        return;
      }
      const validNonEmptyCellKeys: string[] = [];
      const groupNumbers: number[] = [];
      editableRows.forEach((row, rowIndex) => {
        if (row.isSampleRow) {
          return;
        }
        const value = row.groups[group.id] ?? "";
        const parsed = parseStepTokens(value);
        const cellKey = `${group.id}-${rowIndex}`;
        if (!parsed.isValid) {
          invalidStepFormatCellKeys.add(cellKey);
          stepCellErrorMessageByKey.set(cellKey, parsed.errorMessage);
          return;
        }
        if (parsed.numbers.length === 0) {
          return;
        }
        validNonEmptyCellKeys.push(cellKey);
        groupNumbers.push(...parsed.numbers);
      });
      if (groupNumbers.length === 0) {
        return;
      }
      const sortedNumbers = [...groupNumbers].sort((a, b) => a - b);
      const hasDuplicate = sortedNumbers.some((value, index) => index > 0 && value === sortedNumbers[index - 1]);
      const uniqueSortedNumbers = [...new Set(sortedNumbers)];
      const startsFromOne = uniqueSortedNumbers[0] === 1;
      const hasGap = uniqueSortedNumbers.some((value, index) => index > 0 && value !== uniqueSortedNumbers[index - 1] + 1);
      if (!startsFromOne || hasGap || hasDuplicate) {
        const duplicates = sortedNumbers.filter((value, index) => index > 0 && value === sortedNumbers[index - 1]);
        const duplicateSet = [...new Set(duplicates)];
        const max = uniqueSortedNumbers[uniqueSortedNumbers.length - 1];
        const expected = new Set<number>();
        for (let value = 1; value <= max; value += 1) {
          expected.add(value);
        }
        uniqueSortedNumbers.forEach((value) => expected.delete(value));
        const missing = [...expected];
        const detailParts: string[] = [];
        if (!startsFromOne) {
          detailParts.push("must start at 1");
        }
        if (missing.length > 0) {
          detailParts.push(`missing: ${missing.join(",")}`);
        }
        if (duplicateSet.length > 0) {
          detailParts.push(`duplicates: ${duplicateSet.join(",")}`);
        }
        const groupDisplay = group.name.trim() || "(unnamed group)";
        const detailText = detailParts.join("; ");
        const sequenceErrorMessage = `${groupDisplay} sequence error: ${detailText}`;
        groupStepSequenceErrorIds.add(group.id);
        groupStepSequenceErrorMessageById.set(group.id, sequenceErrorMessage);
        validNonEmptyCellKeys.forEach((cellKey) => {
          if (!stepCellErrorMessageByKey.has(cellKey)) {
            stepCellErrorMessageByKey.set(cellKey, sequenceErrorMessage);
          }
        });
      }
    });
    return { invalidStepFormatCellKeys, stepCellErrorMessageByKey, groupStepSequenceErrorIds,
      groupStepSequenceErrorMessageById };
  }, [editableRows, groupColumns]);
  const hasStepTokenError = invalidStepFormatCellKeys.size > 0 || groupStepSequenceErrorIds.size > 0;
  const hasMatrixValidationError = hasGroupIdentityError || hasGroupNameError || hasStepTokenError;
  const firstStepCellError = [...stepCellErrorMessageByKey.values()][0] ?? "";
  const stepTokenErrorMessage = hasStepTokenError ? firstStepCellError : "";
  const selectedGroup = groupColumns.find((group) => group.id === selectedGroupId) ?? null;
  const selectedGroupStepRows = useMemo(() => buildSelectedGroupStepPreviewRows(
    editableRows,
    selectedGroup,
    stepOutputOverrides
  ), [editableRows, selectedGroup, stepOutputOverrides]);
  const selectedGroupPreviewNotes = useMemo(() => buildPreviewStepNoteLookup(importPreview, selectedGroup, selectedGroupStepRows),
    [importPreview, selectedGroup, selectedGroupStepRows]);
  const selectedGroupSamplesValue = selectedGroup ? sampleValues[selectedGroup.id] ?? "" : "";
  const onOpenEditableMatrixDraft = async (): Promise<void> => {
    if (
      editReadOnly ||
      !activeConfirmedMatrixId ||
      savedEditorDraftId ||
      revisionDraftActionState === "opening"
    ) {
      return;
    }
    setRevisionDraftActionState("opening");
    setRevisionDraftActionMessage("Opening editable Matrix draft.");
    try {
      await createMatrixRevisionDraft(projectId);
    } catch (error) {
      if (!(error instanceof ApiRequestError && error.status === 409)) {
        setRevisionDraftActionState("error");
        setRevisionDraftActionMessage(
          parseRequestError(error, "Unable to open an editable Matrix draft.")
        );
        return;
      }
    }
    revisionDraftReloadPendingRef.current = true;
    setSessionReloadGeneration((previous) => previous + 1);
  };
  const selectedGroupStepNotes = selectedGroupStepRows
    .map((row) => {
      const mapped = selectedGroupPreviewNotes.forStep(row);
      const rawNote = mapped?.sourceNote ?? row.sourceStepNote;
      if (!rawNote) {
        return null;
      }
      const body = stripLeadingMarkerPrefix(rawNote);
      return body.length > 0 ? `${row.rawToken} ${body}` : row.rawToken;
    })
    .filter((note): note is string => Boolean(note));
  const dedupedSelectedGroupStepNotes = [...new Set(selectedGroupStepNotes)];
  const selectedGroupItemSectionNotes = selectedGroupStepRows
    .map((row) => {
      const marker = row.sourceRowSnapshotId ? extractMarkerKey(row.suffixNote) : null;
      const mapped = selectedGroupPreviewNotes.forStep(row);
      const markerNote = marker ? selectedGroupPreviewNotes.itemSectionByMarker.get(marker) ?? null : null;
      const rawNote = mapped?.sourceItemSectionNote ?? (markerNote ? replaceItemSectionNoteSection(markerNote, row.sourceSection) : row.sourceItemSectionNote);
      if (!rawNote) {
        return null;
      }
      const concise = formatConciseItemSectionNote(row.stepNo, rawNote);
      return concise.length > 0 ? concise : null;
    })
    .filter((note): note is string => Boolean(note));
  const sampleMarker = selectedGroupSamplesValue.match(/\((\d+|[a-zA-Z])\)|([*#])/);
  const selectedGroupSampleMergeNote = selectedGroup ? sampleMergeNotes[selectedGroup.id] ?? null : null;
  const selectedGroupSampleNotes = [
    selectedGroupPreviewNotes.sampleNote ?? (sampleMarker ? `${sampleMarker[0]}` : null),
    selectedGroupSampleMergeNote,
  ].filter((note): note is string => Boolean(note));
  const hasProjectId = standalone || projectId.trim().length > 0;
  const selectedDraftGroupIds = new Set(
    currentSavePayload.groups
      .filter((group) => group.is_selected)
      .map((group) => group.draft_group_id)
  );
  const hasAnyStepTokenValue = currentSavePayload.cells.some(
    (cell) => selectedDraftGroupIds.has(cell.draft_group_id) && (cell.cell_value ?? "").trim().length > 0
  );
  // Resolve an export snapshot only when the operator requests an output.
  const getTestRecordDraftRequest = () => buildMatrixEditorTestRecordDraftRequest(
    editableRows,
    groupColumns,
    sampleValues,
    currentSavePayload.step_text_overrides,
  );
  const getLlcrCrDraftRequest = () => {
    const request = getTestRecordDraftRequest();
    const selectedGroups = groupColumns.filter((group) => group.isSelected);
    return {
      ...request,
      groups: request.groups.map((group, index) => ({
        ...group, draft_group_id: selectedGroups[index].draftGroupId ?? selectedGroups[index].id,
      })),
      rows: request.rows.map((row, index) => ({
        ...row, draft_row_id: editableRows[index].draftRowId ?? editableRows[index].id,
      })),
      point_profile: pointProfile,
      point_overrides: pointOverrides,
    };
  };
  const canGenerateTestRecord =
    selectedDraftGroupIds.size > 0 && hasAnyStepTokenValue && !hasStepTokenError && !hasGroupIdentityError;
  const canGenerateTestStatus =
    selectedDraftGroupIds.size > 0 &&
    !hasGroupIdentityError &&
    editableRows.some(
      (row) => !row.isSampleRow && row.item.trim().length > 0
    );
  const scheduleCalculation = useMemo(() => calculateMatrixSchedule(
    editableRows.map((row) => ({
      id: row.id,
      isSampleRow: row.isSampleRow,
      dayExpression: row.dayExpression,
      groups: row.groups,
    })),
    groupColumns.map((group) => ({
      id: group.id,
      name: group.name || group.groupKey,
      isSelected: group.isSelected,
    })),
    schedulePlan
  ), [editableRows, groupColumns, schedulePlan]);
  const matrixXlsxExport = useMatrixEditorXlsxExport(projectId, standalone ? planningExportApis : undefined);
  const hasXlsxExportRows = useMemo(() => editableRows.some((row) => !row.isSampleRow &&
    groupColumns.some((group) => group.isSelected && (row.groups[group.id] ?? "").trim().length > 0)),
  [editableRows, groupColumns]);
  const getMatrixXlsxExportRequest = () => buildMatrixEditorXlsxExportRequest({
    projectReference: standalone ? "Planning" : projectReference,
    groups: groupColumns,
    rows: editableRows,
    sampleValues,
    schedule: {
      post_test_buffer_days: schedulePlan.postTestBufferDays,
      sample_received_date: schedulePlan.sampleReceivedDate,
      planned_test_start_date: schedulePlan.plannedTestStartDate,
      planned_test_complete_date: schedulePlan.plannedTestCompleteDate,
      estimated_completion_date: schedulePlan.estimatedCompletionDate,
    },
    timeDisplays: Object.fromEntries(
      groupColumns.map((group) => [
        group.id,
        `${formatPlanningDays(scheduleCalculation.groupDays[group.id] ?? 0)} d`,
      ])
    ),
  });
  const matrixXlsxExportDisabledReason = getMatrixEditorXlsxExportDisabledReason({
    lifecycleMessage: isLifecycleReadonly ? lifecycleReadonlyView.message : "",
    busy: matrixXlsxExport.busy,
    selectedGroupCount: selectedDraftGroupIds.size,
    hasGroupIdentityError,
    groupIdentityErrorMessage,
    hasStepError: hasStepTokenError,
    stepErrorMessage: stepTokenErrorMessage,
    qualifyingRowCount: hasXlsxExportRows ? 1 : 0,
  });
  const hasMatrixDayError = Object.keys(scheduleCalculation.rowErrors).length > 0;
  const invalidSelectedSampleGroupIds = buildInvalidSelectedSampleGroupIds(
    groupColumns,
    sampleValues
  );
  const hasSelectedSampleQuantityError = invalidSelectedSampleGroupIds.size > 0;
  const inputIssues: { id: string; targetId?: string; label: string; message: string }[] = [];
  groupColumns.forEach((group) => {
    if (groupIdentityConflicts.duplicateGroupIds.has(group.id)) {
      inputIssues.push({
        id: `group-identity-${group.id}`,
        targetId: `group-name-${group.id}`,
        label: `Group ${group.name || group.groupKey} identity`,
        message: groupIdentityErrorMessage,
      });
    }
    if (emptyGroupIds.has(group.id) || duplicateGroupIds.has(group.id)) {
      inputIssues.push({ id: `group-name-${group.id}`, label: `Group ${group.groupKey} name`, message: groupNameErrorMessage });
    }
    if (invalidSelectedSampleGroupIds.has(group.id)) {
      inputIssues.push({ id: `samples-${group.id}`, label: `Samples ${group.name || "group"}`, message: "Enter a valid sample quantity." });
    }
    editableRows.forEach((row, rowIndex) => {
      const message = stepCellErrorMessageByKey.get(`${group.id}-${rowIndex}`);
      if (message) inputIssues.push({ id: `step-${group.id}-${row.id}`, label: `Row ${rowIndex + 1} ${group.name || "Group"}`, message });
    });
  });
  editableRows.forEach((row, rowIndex) => {
    const message = scheduleCalculation.rowErrors[row.id];
    if (message) inputIssues.push({ id: `day-${row.id}`, label: `Row ${rowIndex + 1} day`, message });
  });
  const isSourceLineageReplacement =
    Boolean(sessionSourceImportId) &&
    Boolean(activeAuthoritySourceImportId) &&
    sessionSourceImportId !== activeAuthoritySourceImportId;
  const hasMatrixAuthorityChanges =
    !activeConfirmedMatrixId ||
    isSourceLineageReplacement ||
    (activeAuthorityBaselineSignature !== null && currentSaveSignature !== activeAuthorityBaselineSignature) ||
    hasUnsavedChanges ||
    saveState === "dirty" ||
    saveState === "saving" ||
    saveState === "error" ||
    Boolean(savedEditorDraftId);
  const methodVersionSync = useMatrixMethodVersionSync({
    suggest: standalone ? suggestPlanningMethods : undefined,
    planning: standalone,
    projectId,
    rows: editableRows.filter((row) => !row.isSampleRow).map((row) => ({ row_id: row.id, method: row.method })),
    currentSignature: currentSaveSignature,
    disabled: editReadOnly || draftLoading,
    onApply: (updates) => {
      const byRowId = new Map(updates.map((row) => [row.row_id, row]));
      if (!beginEdit()) return;
      setEditableRows((previous) => previous.map((row) => {
        const update = byRowId.get(row.id);
        return update && update.proposed_method && row.method === update.current_method
          ? { ...row, method: update.proposed_method }
          : row;
      }));
    },
  });
  const updatingMatrix = methodVersionSync.busy || matrixImport.inProgress || revisionDraftActionState === "opening";
  const isPublishBusy = confirming || isCancelling || updatingMatrix;
  useLayoutEffect(() => {
    setReview(null);
    setConditionChange(null);
    setChecking(false);
    return () => {
      reviewRequest.current?.abort();
      reviewRequest.current = null;
    };
  }, [projection, projectId, updatingMatrix]);

  const requiresCurrentSavedDraft =
    (hasUnsavedChanges ||
      saveState === "dirty" ||
      saveState === "saving" ||
      saveState === "error" ||
      Boolean(savedEditorDraftId));
  const publishDisabledReason =
    standalone ? (hasMatrixValidationError || hasMatrixDayError ? groupIdentityErrorMessage || groupNameErrorMessage || stepTokenErrorMessage || "Check Matrix values." : pointValidation || (!hasAnyStepTokenValue ? "Add at least one test step." : "")) :
    isLifecycleReadonly
      ? lifecycleReadonlyView.message
      : !hasProjectId
      ? "No project id."
      : hasMatrixValidationError || hasMatrixDayError
        ? groupIdentityErrorMessage || groupNameErrorMessage || stepTokenErrorMessage || Object.values(scheduleCalculation.rowErrors)[0]
        : pointValidation
          ? pointValidation
        : (
            !schedulePlan.plannedTestStartDate ||
            !schedulePlan.plannedTestCompleteDate ||
            !schedulePlan.estimatedCompletionDate ||
            Object.keys(scheduleCalculation.bufferErrors).length > 0 ||
            Boolean(scheduleCalculation.dateError)
          )
          ? Object.values(scheduleCalculation.bufferErrors)[0] ??
            scheduleCalculation.dateError ??
            "Complete Planned start, Test complete and Estimated completion before confirming Matrix."
        : hasSelectedSampleQuantityError
          ? "Sample quantity is required for selected groups."
        : isPublishBusy
          ? "Action in progress."
          : saveState === "saving" || (requiresCurrentSavedDraft && !hasCurrentSavedDraft &&
              (!draftPersistence.needsDraftRecovery || hasUnsavedChanges))
            ? saveState === "error"
              ? "Autosave failed. Retry before confirming."
              : "Saving Matrix draft before confirm..."
          : !hasMatrixAuthorityChanges
            ? "No Matrix changes to confirm."
          : !hasAnyStepTokenValue
            ? "Add at least one step token before confirm."
            : "";
  const canPublishActiveMatrix = publishDisabledReason.length === 0;
  const publishBlockingMessage =
    publishDisabledReason && publishDisabledReason !== "Action in progress."
      ? publishDisabledReason
      : "";
  const visibleGroupColumns = useMemo(
    () => showSelectedGroupsOnly ? groupColumns.filter((group) => group.isSelected) : groupColumns,
    [groupColumns, showSelectedGroupsOnly]
  );
  const visibleRows = editableRows
    .map((row, rowIndex) => ({ row, rowIndex }))
    .filter(({ row }) => {
      if (!showSelectedGroupsOnly) {
        return true;
      }
      return visibleGroupColumns.some(
        (group) => (row.groups[group.id] ?? "").trim().length > 0
      );
    });
  const stepCount = useMemo(() => groupColumns.reduce((total, g) => !g.isSelected ? total :
    total + editableRows.reduce((sum, row) => row.isSampleRow ? sum :
      sum + parseStepTokens(row.groups[g.id] ?? "").tokens.length, 0), 0), [editableRows, groupColumns]);
  const gridSaveStatusMessage =
    saveState === "error" ? AUTO_SAVE_STATUS_COPY.error : "";
  const completionStatusMessage =
    confirmActiveMessage ||
    scheduleMessage ||
    publishBlockingMessage ||
    (saveState === "saving" ? "Saving draft…" : saveState === "saved" ? "Draft saved" :
      activeConfirmedRevision && !currentPlan ? "Review changes before confirming" : "Confirm to return to Workbench");

  const beginEdit = (): boolean => {
    if (editReadOnly || submitting.current) return false;
    setActiveAuthorityConfirmed(false);
    draftPersistence.markUnsaved();
    return true;
  };
  const toggleGroupIncluded = (groupId: string, included: boolean): void => {
    if (!beginEdit()) return;
    setGroupColumns((previous) =>
      previous.map((group) =>
        group.id === groupId ? { ...group, isSelected: included } : group
      )
    );
    setSelectedGroupId(groupId);
    setSelectedRowId(null);
  };

  if (model.error) {
    return <section role="alert">
      <p>{model.error}</p>
      <button type="button" onClick={model.retry}>Retry project information</button>
      <PageBack to={standalone ? "Tools" : "Workbench"} onBack={onBackToWorkbench} />
    </section>;
  }
  if (model.loading || (!standalone && !model.project) || draftLoading) {
    return <p role="status">Loading Matrix…</p>;
  }

  const pushSnapshot = (): void => {
    setUndoStack((previous) => [
      ...previous,
      {
        rows: cloneRows(editableRows),
        groups: cloneGroups(groupColumns),
        schedulePlan,
      }
    ]);
  };

  const getSelectedRowIndex = (): number => editableRows.findIndex((row) => row.id === selectedRowId);

  const updateTextField = (
    rowIndex: number,
    field: keyof Omit<EditableMatrixRow, "groups" | "id">,
    value: string
  ): void => {
    if (!beginEdit()) return;
    setEditableRows((previous) =>
      previous.map((row, index) => (index === rowIndex ? { ...row, [field]: value } : row))
    );
  };

  const updateGroupField = (rowIndex: number, groupId: string, value: string): void => {
    if (!beginEdit()) return;
    setSelectedGroupId(groupId);
    const editedRow = editableRows[rowIndex];
    // Compare against the start of this edit; intermediate keystrokes can temporarily empty a cell.
    if (stepCellEdit.current?.row.id !== editedRow.id || stepCellEdit.current.groupId !== groupId) {
      stepCellEdit.current = { row: editedRow, groupId, overrides: stepOutputOverrides, durations: durationAuthorities, pointOverrides };
    }
    const mapped = remapStepCell(stepCellEdit.current, value);
    setStepOutputOverrides(mapped.overrides);
    setDurationAuthorities(mapped.durations);
    setPointOverrides(mapped.pointOverrides);
    setEditableRows((previous) =>
      previous.map((row, index) =>
        index === rowIndex
          ? {
              ...row,
              groups: {
                ...row.groups,
                [groupId]: value
              }
            }
          : row
      )
    );
  };

  const updateGroupName = (groupId: string, name: string): void => {
    if (!beginEdit()) return;
    setGroupColumns((previous) =>
      previous.map((group) => (group.id === groupId ? { ...group, name } : group))
    );
  };

  const updateStepOutputOverride = (
    key: string,
    field: keyof StepOutputOverride,
    value?: string
  ): void => {
    if (!beginEdit()) return;
    stepCellEdit.current = null;
    setStepOutputOverrides((previous) => ({
      ...previous,
      [key]: {
        ...previous[key],
        [field]: value
      }
    }));
  };

  const addRow = (): void => {
    if (!beginEdit()) return;
    pushSnapshot();
    setEditableRows((previous) => [...previous, buildEmptyRow(groupColumns.map((group) => group.id), previous.length)]);
    setLastMessage("Test item row added");
  };

  const insertRow = (rowIndex: number, direction: "above" | "below"): void => {
    if (!beginEdit()) return;
    pushSnapshot();
    const insertAt = direction === "above" ? rowIndex : rowIndex + 1;
    setEditableRows((previous) => {
      const next = [...previous];
      next.splice(insertAt, 0, buildEmptyRow(groupColumns.map((group) => group.id), insertAt));
      return next;
    });
    setLastMessage(direction === "above" ? "Row inserted above" : "Row inserted below");
  };

  const duplicateRow = (rowIndex: number): void => {
    if (!beginEdit()) return;
    pushSnapshot();
    setEditableRows((previous) => {
      const next = [...previous];
      const source = previous[rowIndex];
      const duplicated: EditableMatrixRow = {
        ...source,
        id: `matrix-row-copy-${Date.now()}-${rowIndex}`,
        draftRowId: null,
        sourceRowSnapshotId: null,
        groups: { ...source.groups }
      };
      next.splice(rowIndex + 1, 0, duplicated);
      return next;
    });
    setLastMessage("Row duplicated");
  };

  const deleteRow = (rowIndex: number): void => {
    if (editableRows[rowIndex]?.sourceRowSnapshotId) {
      setLastMessage("Source test item cannot be deleted");
      return;
    }
    if (editableRows.length <= 1) {
      setLastMessage("At least one test item row is required");
      return;
    }
    if (!beginEdit()) return;
    pushSnapshot();
    const deletingId = editableRows[rowIndex].id;
    setEditableRows((previous) => previous.filter((row) => row.id !== deletingId));
    setSelectedRowId((previous) => (previous === deletingId ? null : previous));
    setLastMessage("Row deleted");
  };

  const moveRow = (rowIndex: number, direction: "up" | "down"): void => {
    if (direction === "up" && rowIndex === 0) {
      setLastMessage("First row cannot move up");
      return;
    }
    if (direction === "down" && rowIndex === editableRows.length - 1) {
      setLastMessage("Last row cannot move down");
      return;
    }
    if (!beginEdit()) return;
    pushSnapshot();
    setEditableRows((previous) => {
      const next = [...previous];
      const target = direction === "up" ? rowIndex - 1 : rowIndex + 1;
      const [row] = next.splice(rowIndex, 1);
      next.splice(target, 0, row);
      return next;
    });
    setLastMessage(direction === "up" ? "Row moved up" : "Row moved down");
  };

  const addGroup = (): void => {
    if (!beginEdit()) return;
    pushSnapshot();
    const identity = allocateManualGroupIdentity([...groupColumns, ...retiredGroups.current]);
    const nextId = identity.id;
    setGroupColumns((previous) => [
      ...previous,
      {
        id: nextId,
        name: "",
        draftGroupId: null,
        sourceGroupSnapshotId: null,
        groupKey: identity.groupKey,
        isSelected: true,
        isSourceBacked: false,
        sampleNote: null,
      },
    ]);
    setEditableRows((previous) =>
      previous.map((row) => ({
        ...row,
        groups: {
          ...row.groups,
          [nextId]: ""
        }
      }))
    );
    setLastMessage("Group column added");
  };

  const insertGroup = (groupId: string, direction: "left" | "right"): void => {
    const currentIndex = groupColumns.findIndex((group) => group.id === groupId);
    if (currentIndex < 0) {
      return;
    }
    if (!beginEdit()) return;
    pushSnapshot();
    const identity = allocateManualGroupIdentity([...groupColumns, ...retiredGroups.current]);
    const nextId = identity.id;
    const insertAt = direction === "left" ? currentIndex : currentIndex + 1;
    setGroupColumns((previous) => {
      const next = [...previous];
      next.splice(insertAt, 0, {
        id: nextId,
        name: "",
        draftGroupId: null,
        sourceGroupSnapshotId: null,
        groupKey: identity.groupKey,
        isSelected: true,
        isSourceBacked: false,
        sampleNote: null,
      });
      return next;
    });
    setEditableRows((previous) =>
      previous.map((row) => ({
        ...row,
        groups: {
          ...row.groups,
          [nextId]: ""
        }
      }))
    );
    setLastMessage("Group column inserted");
  };

  const duplicateGroup = (groupId: string): void => {
    const currentIndex = groupColumns.findIndex((group) => group.id === groupId);
    if (currentIndex < 0) {
      return;
    }
    if (!beginEdit()) return;
    pushSnapshot();
    const sourceGroup = groupColumns[currentIndex];
    const identity = allocateManualGroupIdentity([...groupColumns, ...retiredGroups.current]);
    const nextId = identity.id;
    setGroupColumns((previous) => {
      const next = [...previous];
      next.splice(currentIndex + 1, 0, {
        id: nextId,
        name: sourceGroup.name,
        draftGroupId: null,
        sourceGroupSnapshotId: null,
        groupKey: identity.groupKey,
        isSelected: sourceGroup.isSelected,
        isSourceBacked: false,
        sampleNote: sourceGroup.sampleNote,
      });
      return next;
    });
    setEditableRows((previous) =>
      previous.map((row) => ({
        ...row,
        groups: {
          ...row.groups,
          [nextId]: row.groups[groupId]
        }
      }))
    );
    setLastMessage("Group column duplicated");
  };

  const deleteGroup = (groupId: string): void => {
    const targetGroup = groupColumns.find((group) => group.id === groupId);
    if (targetGroup?.isSourceBacked) {
      toggleGroupIncluded(groupId, false);
      setLastMessage("Source group excluded");
      return;
    }
    if (groupColumns.length <= 1) {
      setLastMessage("At least one group column is required");
      return;
    }
    if (!beginEdit()) return;
    pushSnapshot();
    if (targetGroup) retiredGroups.current.push({ id: groupId, groupKey: targetGroup.groupKey });
    setGroupColumns((previous) => previous.filter((group) => group.id !== groupId));
    setEditableRows((previous) =>
      previous.map((row) => {
        const groups = { ...row.groups };
        delete groups[groupId];
        return { ...row, groups };
      })
    );
    setSelectedGroupId((previous) => (previous === groupId ? null : previous));
    setLastMessage("Group column deleted");
  };

  const setRowSampleClassification = (rowIndex: number, isSampleRow: boolean): void => {
    if (!beginEdit()) return;
    setEditableRows((previous) =>
      previous.map((row, index) => (index === rowIndex ? { ...row, isSampleRow } : row))
    );
  };

  const includeSourceGroup = (groupId: string): void => {
    toggleGroupIncluded(groupId, true);
    setLastMessage("Source group included");
  };

  const moveGroup = (groupId: string, direction: "left" | "right"): void => {
    const currentIndex = groupColumns.findIndex((group) => group.id === groupId);
    if (currentIndex < 0) {
      return;
    }
    if (direction === "left" && currentIndex === 0) {
      setLastMessage("First group cannot move left");
      return;
    }
    if (direction === "right" && currentIndex === groupColumns.length - 1) {
      setLastMessage("Last group cannot move right");
      return;
    }
    if (!beginEdit()) return;
    pushSnapshot();
    setGroupColumns((previous) => {
      const next = [...previous];
      const target = direction === "left" ? currentIndex - 1 : currentIndex + 1;
      const [item] = next.splice(currentIndex, 1);
      next.splice(target, 0, item);
      return next;
    });
    setLastMessage(direction === "left" ? "Group column moved left" : "Group column moved right");
  };

  const openRowContextMenu = (event: MouseEvent, rowIndex: number): void => {
    event.preventDefault();
    if (editReadOnly || submitting.current) return;
    setSelectedRowId(editableRows[rowIndex].id);
    setSelectedGroupId(null);
    setContextMenu({ kind: "row", rowIndex, x: event.clientX, y: event.clientY });
  };

  const openGroupContextMenu = (event: MouseEvent, groupId: string): void => {
    event.preventDefault();
    if (editReadOnly || submitting.current) return;
    setSelectedGroupId(groupId);
    setSelectedRowId(null);
    setContextMenu({ kind: "group", groupId, x: event.clientX, y: event.clientY });
  };

  const runContextAction = (action: () => void): void => {
    if (!editReadOnly && !submitting.current) action();
    setContextMenu(null);
  };

  const selectRow = (rowId: string): void => {
    setSelectedRowId(rowId);
    setSelectedGroupId(null);
    setContextMenu(null);
  };

  const selectGroup = (groupId: string): void => {
    setSelectedGroupId(groupId);
    setSelectedRowId(null);
    setContextMenu(null);
  };

  const onGenerateTestRecordPreview = async (): Promise<void> => {
    if (isLifecycleReadonly) {
      setTestRecordState("error");
      setTestRecordMessage(lifecycleReadonlyView.message);
      return;
    }
    if (!canGenerateTestRecord) {
      setTestRecordState("error");
      setTestRecordMessage(
        hasStepTokenError
          ? "Fix Matrix step numbering before generating a Test Record preview."
          : "Select at least one group with Matrix steps before generating a Test Record preview."
      );
      return;
    }
    setTestRecordState("loading");
    setTestRecordConfirmation(null);
    setTestRecordMessage("Checking Test Record destination...");
    try {
      const testRecordDraftRequest = getTestRecordDraftRequest();
      const preview = await previewMatrixEditorTestRecordPublication(
        projectId,
        testRecordDraftRequest
      );
      if (preview.status === "blocked") {
        throw new Error(preview.blockers[0] ?? "Test Record cannot be saved.");
      }
      if (preview.mode === "download") {
        setTestRecordConfirmation(preview);
        setTestRecordState("idle");
        setTestRecordMessage("Confirm the Test Record preview download.");
        return;
      }
      if (preview.status === "conflict") {
        setTestRecordConfirmation(preview);
        setTestRecordState("idle");
        setTestRecordMessage("An existing Test Record needs a replacement choice.");
        return;
      }
      const result = await publishMatrixEditorTestRecord(projectId, {
        ...testRecordDraftRequest,
        preview_token: preview.preview_token,
        conflict_action: "none",
      });
      setTestRecordState("success");
      setTestRecordMessage(`Saved ${result.file_name} to Submitted Material.`);
    } catch (error) {
      setTestRecordState("error");
      setTestRecordMessage(
        parseRequestError(error, "Failed to generate Test Record preview.")
      );
    }
  };

  const confirmTestRecordDownload = async (): Promise<void> => {
    if (!testRecordConfirmation || testRecordConfirmation.mode !== "download") {
      return;
    }
    setTestRecordState("loading");
    setTestRecordMessage("Generating Test Record preview...");
    try {
      const response = await generateMatrixEditorTestRecordDraftDownload(projectId, {
        ...getTestRecordDraftRequest(),
        preview_token: testRecordConfirmation.preview_token,
      });
      triggerBlobDownload(
        response.blob,
        testRecordDraftFileName(projectReference, projectId)
      );
      const wasUnconfirmed = testRecordConfirmation.authority_status === "unconfirmed";
      setTestRecordConfirmation(null);
      setTestRecordState("success");
      setTestRecordMessage(
        wasUnconfirmed
          ? "Downloaded unconfirmed Test Record preview."
          : "Downloaded confirmed Test Record preview."
      );
    } catch (error) {
      setTestRecordState("error");
      setTestRecordMessage(
        parseRequestError(error, "Failed to generate Test Record preview.")
      );
    }
  };

  const resolveTestRecordConflict = async (
    action: "archive" | "recycle"
  ): Promise<void> => {
    if (!testRecordConfirmation) {
      return;
    }
    setTestRecordState("loading");
    setTestRecordMessage(
      action === "archive"
        ? "Archiving the existing Test Record..."
        : "Moving the existing Test Record to Recycle Bin..."
    );
    try {
      const result = await publishMatrixEditorTestRecord(projectId, {
        ...getTestRecordDraftRequest(),
        preview_token: testRecordConfirmation.preview_token,
        conflict_action: action,
      });
      setTestRecordConfirmation(null);
      setTestRecordState("success");
      setTestRecordMessage(
        action === "archive" && result.archive_path
          ? `Saved ${result.file_name}; archived the previous file in History.`
          : `Saved ${result.file_name} to Submitted Material.`
      );
    } catch (error) {
      setTestRecordState("error");
      setTestRecordMessage(
        parseRequestError(error, "Failed to replace the existing Test Record.")
      );
    }
  };

  const onGenerateTestStatusPreview = async (): Promise<void> => {
    if (isLifecycleReadonly) {
      setTestStatusState("error");
      setTestStatusMessage(lifecycleReadonlyView.message);
      return;
    }
    if (!canGenerateTestStatus) {
      setTestStatusState("error");
      setTestStatusMessage("Select at least one Matrix group before generating Test Status.");
      return;
    }
    setTestStatusState("loading");
    setTestStatusMessage("Generating Test Status draft...");
    try {
      const response = await generateMatrixEditorTestStatusDraftDownload(projectId, {
        ...getTestRecordDraftRequest(),
        project_reference: projectReference,
      });
      triggerBlobDownload(
        response.blob,
        response.fileName ?? `${projectId} test status.xlsx`
      );
      setTestStatusState("success");
      setTestStatusMessage("Downloaded Test Status draft.");
    } catch (error) {
      setTestStatusState("error");
      setTestStatusMessage(parseRequestError(error, "Failed to generate Test Status draft."));
    }
  };

  const onConfirmMatrix = async (reviewed?: MatrixImpact, action?: ConditionAction): Promise<void> => {
    if (standalone) {if (await draftPersistence.retainPlanning()) onEvaluateFees?.(); return;}
    if (isLifecycleReadonly) {
      setConfirmActiveMessage(lifecycleReadonlyView.message);
      return;
    }
    if (submitting.current || reviewRequest.current || (review && reviewed !== review)) return;
    if (Boolean(conditionChange) !== Boolean(action)) return;
    if (!canPublishActiveMatrix) {
      if (
        publishDisabledReason &&
        publishDisabledReason !== "Sample quantity is required for selected groups."
      ) {
        setConfirmActiveMessage(publishDisabledReason);
      }
      return;
    }
    let signature = reviewed?.review_signature;
    if (!currentPlan && activeConfirmedMatrixId && !reviewed) {
      const request = new AbortController();
      reviewRequest.current = request;
      setChecking(true);
      setConfirmActiveState("idle");
      setConfirmActiveMessage("");
      try {
        const impact = await matrixImpact(projectId, projection, request.signal);
        if (request.signal.aborted) return;
        if (impact.active_confirmed_matrix_id !== activeConfirmedMatrixId ||
            impact.active_confirmed_revision !== activeConfirmedRevision) {
          setConfirmActiveState("error");
          setConfirmActiveMessage("Matrix authority changed. Reload before reviewing this revision.");
          return;
        }
        signature = impact.review_signature;
        if (!signature) {
          setConfirmActiveState("error");
          setConfirmActiveMessage("Incomplete revision check. Reload before confirming.");
          return;
        }
        if (impact.changes.length || impact.warnings.length || impact.before_steps !== impact.after_steps) {
          setReview(impact);
          return;
        }
      } catch (error) {
        if (!request.signal.aborted) {
          setConfirmActiveState("error");
          setConfirmActiveMessage(parseRequestError(error, "Could not check the Matrix revision. Try again."));
        }
        return;
      } finally {
        if (reviewRequest.current === request) reviewRequest.current = null;
        if (!request.signal.aborted) setChecking(false);
      }
    }
    setReview(null);
    setConditionChange(null);
    const confirmationChecks = {
      ...(!currentPlan && activeConfirmedMatrixId
        ? { reviewed_matrix_id: activeConfirmedMatrixId, reviewed_signature: signature } : {}),
      expected_legacy_schedule_revision_id: scheduleWorkspace?.confirmed_revision?.revision_id ?? null,
      expected_legacy_schedule_fingerprint: scheduleWorkspace?.confirmed_revision?.fingerprint ?? null,
    };
    const promptConditionChange = (error: unknown): boolean => {
      const change = currentPlan && readConditionChange(error);
      if (!change) return false;
      setConditionChange(change);
      setConfirmActiveState("idle");
      setConfirmActiveMessage("");
      return true;
    };
    const handleConfirmResponse = (
      response: MatrixEditorSessionConfirmResponse
    ): void => {
      if (!submitting.current) return;
      if (response.publish_status === "no_change") {
        setConfirmActiveState("idle");
        setConfirmActiveMessage(response.message);
        draftPersistence.acceptNoChange(currentSaveSignature);
        onBackToWorkbench();
        return;
      }
      setConfirmActiveState("success");
      setActiveAuthorityConfirmed(true);
      setConfirmActiveMessage(response.message);
      onBackToWorkbench();
    };
    submitting.current = true;
    setContextMenu(null);
    setConfirmActiveState("loading");
    setConfirmActiveMessage("Confirming matrix...");
    try {
      const response = await confirmMatrixEditorSession(projectId, {
        ...draftPersistence.buildConfirmRequest(MVP_REVISION_CONFIRMED_BY),
        ...confirmationChecks,
        ...(action && conditionChange ? { condition_action: action, condition_token: conditionChange.change_token } : {}),
      });
      handleConfirmResponse(response);
    } catch (error) {
      if (!submitting.current || promptConditionChange(error)) return;
      if (
        error instanceof ApiRequestError &&
        error.status === 409 &&
        error.detail &&
        typeof error.detail === "object" &&
        "code" in error.detail &&
        (error.detail as { code?: unknown }).code === "matrix_editor_draft_conflict"
      ) {
        setConfirmActiveMessage(currentPlan ? "Checking the saved Matrix draft..." : "Recovering Matrix draft before confirmation...");
        try {
          const latestSeed = await fetchMatrixEditorSession(projectId);
          if (!submitting.current) return;
          if ((latestSeed.current_plan === true) !== currentPlan) {
            throw new Error("Reload the current Matrix before confirming.");
          }
          // Protected records also return a draft conflict. Keep that reason when the draft still matches.
          if (currentPlan && savedEditorDraftId && latestSeed.editor_draft_id === savedEditorDraftId &&
              latestSeed.saved_payload_signature === draftPersistence.savedPayloadSignature) {
            setConfirmActiveState("error");
            setConfirmActiveMessage(parseRequestError(error, "Confirm failed."));
            return;
          }
          const recoveredRequest = await draftPersistence.recoverSavedDraft(latestSeed, MVP_REVISION_CONFIRMED_BY);
          if (!submitting.current) return;
          // A recovered draft has new credentials. Never replay an earlier condition choice.
          const retryResponse = await confirmMatrixEditorSession(projectId, {
            ...recoveredRequest,
            ...confirmationChecks,
          });
          handleConfirmResponse(retryResponse);
          return;
        } catch (retryError) {
          if (!submitting.current || promptConditionChange(retryError)) return;
          setConfirmActiveState("error");
          setConfirmActiveMessage(`Matrix confirmation could not complete. Your edits remain here. ${parseRequestError(retryError, "Retry confirmation after checking the connection.")}`);
          return;
        }
      }
      if (error instanceof ApiRequestError && error.status === 409 &&
          error.detail && typeof error.detail === "object" && "code" in error.detail &&
          (error.detail as { code?: unknown }).code === "active_matrix_changed") {
        setConfirmActiveState("error");
        setConfirmActiveMessage("Matrix authority changed. Your edits remain here; reload the current Matrix before confirming.");
        return;
      }
      setConfirmActiveState("error");
      if (error instanceof ApiRequestError && error.status === 409 &&
          error.detail && typeof error.detail === "object" && "code" in error.detail &&
          error.detail.code === "matrix_review_changed") {
        setConfirmActiveMessage("The plan changed after review. Reload and check the current draft before confirming.");
        return;
      }
      setConfirmActiveMessage(parseRequestError(error, "Confirm failed."));
    } finally {
      submitting.current = false;
    }
  };
  const contextMenuGroup =
    contextMenu?.kind === "group"
      ? groupColumns.find((group) => group.id === contextMenu.groupId) ?? null
      : null;
  const contextMenuRow =
    contextMenu?.kind === "row" ? editableRows[contextMenu.rowIndex] ?? null : null;

  const matrixCommandbar = (
    <div aria-label="Matrix actions" className="matrix-editor-commandbar">
      <div className="matrix-editor-commandbar-context">
        <p className="matrix-editor-project-identity" title={standalone ? "Standalone planning" : matrixEditorIdentityLine}>
          {standalone ? "Standalone planning" : matrixEditorIdentityLine}
        </p>
      </div>
      <ActionBar label="Matrix files" className="matrix-editor-commandbar-actions">
        {standalone && onNewPlanningMatrix ? (
          <ActionButton icon="plus" size="compact" onClick={onNewPlanningMatrix}>New planning Matrix</ActionButton>
        ) : null}
        <ActionButton icon="tray-import" size="compact"
          disabled={editReadOnly || matrixImport.inProgress}
          title={isLifecycleReadonly ? lifecycleReadonlyView.message : undefined}
          onClick={() => void matrixImport.chooseSource()}
        >
          Import Matrix
        </ActionButton>
        <MatrixEditorXlsxExportButton
          disabledReason={matrixXlsxExportDisabledReason}
          busy={matrixXlsxExport.busy}
          onExport={() => {
            if (!matrixXlsxExportDisabledReason) {
              void matrixXlsxExport.exportSnapshot(getMatrixXlsxExportRequest());
            }
          }}
        />
        {!standalone && <><ActionButton icon="file" size="compact" busy={testRecordState === "loading"}
          disabled={
            isLifecycleReadonly || !canGenerateTestRecord || testRecordState === "loading"
          }
          title={isLifecycleReadonly ? lifecycleReadonlyView.message : undefined}
          onClick={() => void onGenerateTestRecordPreview()}
        >
          {testRecordState === "loading" ? "Generating..." : "Test record"}
        </ActionButton>
        <ActionButton icon="list" size="compact" busy={testStatusState === "loading"}
          disabled={
            isLifecycleReadonly || !canGenerateTestStatus || testStatusState === "loading"
          }
          title={isLifecycleReadonly ? lifecycleReadonlyView.message : undefined}
          onClick={() => void onGenerateTestStatusPreview()}
        >
          {testStatusState === "loading" ? "Generating..." : "Test Status"}
        </ActionButton></>}
      </ActionBar>
    </div>
  );

  return (
    <section className="workbench-page matrix-editor-shell matrix-editor-target-shell" onClick={() => setContextMenu(null)}>
      <PageBack to={standalone ? "Tools" : "Workbench"}
        disabled={checking || isPublishBusy || matrixImport.inProgress}
        pending={!standalone && (hasUnsavedChanges || saveState === "saving")}
        blocked={draftPersistence.cannotRetainDraft}
        onBack={async () => {
          if (!standalone || await draftPersistence.retainPlanning()) onBackToWorkbench();
        }} />
      {topBarActionsRoot ? createPortal(matrixCommandbar, topBarActionsRoot) : matrixCommandbar}
      <div className="matrix-editor-scroll" role="region" aria-label="Matrix editor content" tabIndex={0} ref={editorScrollRef}>

      {isLifecycleReadonly ? (
        <div className="matrix-editor-state-banner" role="status">
          <strong>{lifecycleReadonlyView.title}</strong>
          <span>{lifecycleReadonlyView.message}</span>
        </div>
      ) : null}

      {testRecordMessage ? (
        <section
          className={`matrix-editor-save-status${
            testRecordState === "error" ? " matrix-editor-save-status-error" : ""
          }`}
        >
          {testRecordMessage}
        </section>
      ) : null}
      {testRecordConfirmation ? (
        <section
          aria-describedby="test-record-conflict-description"
          aria-labelledby="test-record-conflict-title"
          aria-modal="true"
          className="matrix-editor-test-record-conflict-backdrop"
          role="alertdialog"
        >
          <article className="matrix-editor-test-record-conflict-panel">
            {testRecordConfirmation.mode === "download" ? (
              <>
                <h3 id="test-record-conflict-title">
                  {testRecordConfirmation.authority_status === "unconfirmed"
                    ? "Download Test Record draft preview?"
                    : "Download Test Record preview?"}
                </h3>
                <p id="test-record-conflict-description">
                  {testRecordConfirmation.authority_status === "unconfirmed"
                    ? "The current content is an unconfirmed draft. The preview will download to your system Downloads folder and will not change any official file in the project folder."
                    : "The Matrix is confirmed, but there is no available project folder. The preview will download to your system Downloads folder and will not be registered as an official project file."}
                </p>
                <div className="matrix-editor-test-record-conflict-actions">
                  <ActionButton icon="download" variant="primary"
                    disabled={testRecordState === "loading"}
                    onClick={() => void confirmTestRecordDownload()}
                  >
                    {testRecordConfirmation.authority_status === "unconfirmed"
                      ? "Download draft preview"
                      : "Download preview"}
                  </ActionButton>
                  <ActionButton icon="close" variant="secondary"
                    disabled={testRecordState === "loading"}
                    onClick={() => {
                      setTestRecordConfirmation(null);
                      setTestRecordState("idle");
                      setTestRecordMessage("Test Record generation cancelled.");
                    }}
                  >
                    Cancel
                  </ActionButton>
                </div>
              </>
            ) : (
              <>
                <h3 id="test-record-conflict-title">Replace existing Test Record?</h3>
                <p id="test-record-conflict-description">
                  A file with the same name already exists in Submitted Material. Choose what to do
                  with the existing Word document before the new version is saved.
                </p>
                {testRecordConfirmation.existing_modified_at ? (
                  <p className="fine-print">
                    Existing file modified: {new Date(testRecordConfirmation.existing_modified_at).toLocaleString()}
                  </p>
                ) : null}
                <div className="matrix-editor-test-record-conflict-actions">
                  <ActionButton icon="archive" variant="primary"
                    disabled={testRecordState === "loading"}
                    onClick={() => void resolveTestRecordConflict("archive")}
                  >
                    Archive old file
                  </ActionButton>
                  <ActionButton icon="trash" variant="risk"
                    disabled={testRecordState === "loading"}
                    onClick={() => void resolveTestRecordConflict("recycle")}
                  >
                    Move old file to Recycle Bin
                  </ActionButton>
                  <ActionButton icon="close" variant="secondary"
                    disabled={testRecordState === "loading"}
                    onClick={() => {
                      setTestRecordConfirmation(null);
                      setTestRecordState("idle");
                      setTestRecordMessage("Test Record replacement cancelled.");
                    }}
                  >
                    Cancel
                  </ActionButton>
                </div>
              </>
            )}
          </article>
        </section>
      ) : null}
      {testStatusMessage ? (
        <section
          className={`matrix-editor-save-status${
            testStatusState === "error" ? " matrix-editor-save-status-error" : ""
          }`}
        >
          {testStatusMessage}
        </section>
      ) : null}
      {matrixXlsxExport.error || matrixXlsxExport.message ? (
        <section
          className={`matrix-editor-save-status${
            matrixXlsxExport.error ? " matrix-editor-save-status-error" : ""
          }`}
          role="status"
        >
          {matrixXlsxExport.error || matrixXlsxExport.message}
        </section>
      ) : null}
      {matrixXlsxExport.confirmation ? (
        <section
          aria-describedby="matrix-xlsx-conflict-description"
          aria-labelledby="matrix-xlsx-conflict-title"
          aria-modal="true"
          className="official-output-conflict-backdrop"
          role="alertdialog"
        >
          <article className="official-output-conflict-panel">
            {matrixXlsxExport.confirmation.mode === "download" ? (
              <>
                <h3 id="matrix-xlsx-conflict-title">
                  {matrixXlsxExport.confirmation.authority_status === "unconfirmed"
                    ? "Download Matrix draft preview?"
                    : "Download Matrix preview?"}
                </h3>
                <p id="matrix-xlsx-conflict-description">
                  {standalone
                    ? "Download this planning Matrix to your system Downloads folder. Your Tools editing session will be retained."
                    : matrixXlsxExport.confirmation.authority_status === "unconfirmed"
                    ? "The current Matrix content is an unconfirmed draft. The preview will download to your system Downloads folder and will not change any official file in the project folder."
                    : "The Matrix is confirmed, but there is no available project folder. The preview will download to your system Downloads folder and will not be registered as an official project file."}
                </p>
                <div className="official-output-conflict-actions">
                  <ActionButton icon="download" variant="primary"
                    disabled={matrixXlsxExport.busy}
                    onClick={() => void matrixXlsxExport.confirmDownload()}
                  >
                    {matrixXlsxExport.confirmation.authority_status === "unconfirmed"
                      ? "Download draft preview"
                      : "Download preview"}
                  </ActionButton>
                  <ActionButton icon="close" variant="secondary"
                    disabled={matrixXlsxExport.busy}
                    onClick={matrixXlsxExport.cancelConfirmation}
                  >
                    Cancel
                  </ActionButton>
                </div>
              </>
            ) : (
              <>
                <h3 id="matrix-xlsx-conflict-title">Replace existing Matrix workbook?</h3>
                <p id="matrix-xlsx-conflict-description">
                  A file with the same name already exists in Source Book. Choose what to do
                  with the existing workbook before the confirmed Matrix is saved.
                </p>
                {matrixXlsxExport.confirmation.existing_modified_at ? (
                  <p className="fine-print">
                    Existing file modified:{" "}
                    {new Date(matrixXlsxExport.confirmation.existing_modified_at).toLocaleString()}
                  </p>
                ) : null}
                <div className="official-output-conflict-actions">
                  <ActionButton icon="archive" variant="primary"
                    disabled={matrixXlsxExport.busy}
                    onClick={() => void matrixXlsxExport.resolveConflict("archive")}
                  >
                    Archive old file
                  </ActionButton>
                  <ActionButton icon="trash" variant="risk"
                    disabled={matrixXlsxExport.busy}
                    onClick={() => void matrixXlsxExport.resolveConflict("recycle")}
                  >
                    Move old file to Recycle Bin
                  </ActionButton>
                  <ActionButton icon="close" variant="secondary"
                    disabled={matrixXlsxExport.busy}
                    onClick={matrixXlsxExport.cancelConfirmation}
                  >
                    Cancel
                  </ActionButton>
                </div>
              </>
            )}
          </article>
        </section>
      ) : null}
      <input
        ref={matrixImport.fileInputRef}
        accept=".pdf,.doc,.docx,.xlsx"
        disabled={editReadOnly || matrixImport.actionBusy}
        style={{ display: "none" }}
        type="file"
        onChange={(event) => void matrixImport.onFileChange(event)}
      />
      {matrixImport.openingPreview ? (
        <section
          aria-describedby="matrix-import-opening-description"
          aria-labelledby="matrix-import-opening-title"
          aria-modal="true"
          className="matrix-editor-import-opening-backdrop"
          role="alertdialog"
        >
          <article className="matrix-editor-import-opening-panel" aria-busy="true">
            <div className="matrix-editor-import-opening-spinner" aria-hidden="true" />
            <div className="matrix-editor-import-opening-copy">
              <h3 id="matrix-import-opening-title">Searching for Matrix</h3>
              <p id="matrix-import-opening-description">
                ConnLab is reading the source document and preparing the preview.
              </p>
            </div>
          </article>
        </section>
      ) : null}
      {importSourcePicker ? (
        <MatrixImportSourceCandidatePicker
          candidates={importSourcePicker.candidates}
          sourceTitle={importSourcePicker.sourceTitle}
          loading={importSourcePicker.loading}
          previewBusy={importSourcePicker.previewBusy}
          error={importSourcePicker.error}
          onCancel={importSourcePicker.close}
          onUploadOtherFile={importSourcePicker.uploadOtherFile}
          onUseCandidate={(sourceAssetId) => void importSourcePicker.preview(sourceAssetId)}
        />
      ) : null}
      {importDialog ? (
        <MatrixImportDialog dialog={importDialog} readOnly={editReadOnly} />
      ) : null}
      <MatrixImportStandardVersionChoiceDialog
        busy={matrixImport.standardVersionChoice.busy}
        error={matrixImport.standardVersionChoice.error}
        onChooseFile={() => void matrixImport.standardVersionChoice.chooseFile()}
        onClose={matrixImport.standardVersionChoice.close}
        onSkip={() => void matrixImport.standardVersionChoice.skip()}
        open={matrixImport.standardVersionChoice.isOpen}
      />
      {matrixImport.commitMessage ? (
        <p aria-live="polite" className="matrix-editor-import-status-success" role="status">
          {matrixImport.commitMessage}
        </p>
      ) : null}
      {matrixImport.commitWarning ? (
        <p aria-live="polite" className="matrix-editor-import-status-warning" role="status">
          {matrixImport.commitWarning}
        </p>
      ) : null}
      {inputIssues.length > 0 ? (
        <section aria-label="Matrix input errors" className="matrix-editor-input-errors">
          <strong>{inputIssues.length} input issues — select an issue to locate it</strong>
          <ul>
            {inputIssues.map((issue) => (
              <li key={issue.id}>
                <button type="button" onClick={() => {
                  setShowSelectedGroupsOnly(false);
                  setErrorFocusLabel(issue.targetId ?? issue.id);
                }}>{issue.label}: {issue.message}</button>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      <section className="matrix-editor-studio" ref={editorSurfaceRef}>
        <section className="matrix-editor-grid-surface">
            <div className="matrix-editor-grid-controls">
              <span className="mx-count">{selectedDraftGroupIds.size} groups · {editableRows.filter(row => !row.isSampleRow).length} items · {stepCount} steps</span>
              <div className="matrix-editor-grid-control-actions">
                <ActionButton icon="refresh" size="compact" busy={methodVersionSync.busy}
                  disabled={editReadOnly || draftLoading || methodVersionSync.busy}
                  onClick={() => void methodVersionSync.syncMethods()}
                >
                  {methodVersionSync.busy ? "Updating Method versions..." : "Update Method versions"}
                </ActionButton>
              </div>
              {methodVersionSync.error || methodVersionSync.message ? (
                <span className={`matrix-editor-method-sync-status${methodVersionSync.error ? " is-error" : ""}`} role="status">
                  {methodVersionSync.error || methodVersionSync.message}
                </span>
              ) : null}
              <label className="matrix-editor-filter-toggle">
                <input
                  aria-label="Show selected groups only"
                  type="checkbox"
                  checked={showSelectedGroupsOnly}
                  disabled={isLifecycleReadonly}
                  onChange={(event) => setShowSelectedGroupsOnly(event.target.checked)}
                />
                Show selected groups only
              </label>
              {gridSaveStatusMessage ? (
                <span className="matrix-editor-grid-save-error" role="status">
                  {gridSaveStatusMessage}
                </span>
              ) : null}
            </div>
          <div className="matrix-editor-main-table-wrap" ref={gridScrollRef}>
            <table
              className="matrix-editor-main-table"
              style={{ "--mx-group-count": visibleGroupColumns.length } as CSSProperties}
            >
              <colgroup>
                <col span={7} />
                {visibleGroupColumns.map((group) => (
                  <col
                    key={group.id}
                    className={selectedGroupId === group.id ? "matrix-editor-group-selected-cell" : undefined}
                  />
                ))}
              </colgroup>
              <thead>
                <tr>
                  <th className="matrix-editor-row-selector-head">No.</th>
                  <th>Test Item</th>
                  <th>Section</th>
                  <th>Method</th>
                  <th>Condition</th>
                  <th>Requirement</th>
                  <th>Day</th>
                  {visibleGroupColumns.map((group) => (
                    <th
                      className={`matrix-editor-group-band${selectedGroupId === group.id ? " matrix-editor-group-selected" : ""}`}
                      key={group.id}
                      onClick={() => selectGroup(group.id)}
                      onContextMenu={(event) => openGroupContextMenu(event, group.id)}
                    >
                      <div className="matrix-editor-group-header-content">
                        {!showSelectedGroupsOnly ? (
                          <label className="matrix-editor-group-include-control">
                            <input
                              aria-label={`Include group ${group.name || group.groupKey}`}
                              type="checkbox"
                              checked={group.isSelected}
                              disabled={editReadOnly}
                              onChange={(event) => {
                                event.stopPropagation();
                                toggleGroupIncluded(group.id, event.target.checked);
                              }}
                            />
                          </label>
                        ) : null}
                        <input
                          className={`matrix-editor-group-name-input${group.name.trim() === "" ? " is-empty" : ""}${duplicateGroupIds.has(group.id) ? " is-duplicate" : ""}`}
                          aria-label={`Group ${group.groupKey} name`}
                          id={`group-name-${group.id}`}
                          aria-invalid={emptyGroupIds.has(group.id) || duplicateGroupIds.has(group.id) || undefined}
                          disabled={editReadOnly}
                          type="text"
                          value={group.name}
                          onClick={(event) => {
                            event.stopPropagation();
                            setSelectedGroupId(group.id);
                            setSelectedRowId(null);
                            setContextMenu(null);
                          }}
                          onFocus={() => {
                            setSelectedGroupId(group.id);
                            setSelectedRowId(null);
                            setContextMenu(null);
                          }}
                          onChange={(event) => updateGroupName(group.id, event.target.value)}
                        />
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody onBlur={() => { stepCellEdit.current = null; }}>
                <MatrixGridRows
                  rows={visibleRows}
                  groups={visibleGroupColumns}
                  selectedRowId={selectedRowId}
                  readOnly={editReadOnly}
                  dayErrors={scheduleCalculation.rowErrors}
                  stepErrors={stepCellErrorMessageByKey}
                  actions={{ selectRow, selectGroup, openRowContextMenu, updateTextField, updateGroupField }}
                />
                <tr>
                  <td />
                  <td className="matrix-editor-sample-label-cell">Samples Quantity (PCS)</td>
                  <td />
                  <td />
                  <td />
                  <td />
                  <td />
                  {visibleGroupColumns.map((group) => (
                    <td key={`sample-${group.id}`}>
                      <MatrixAutoGrowTextarea
                        ariaLabel={`Samples ${group.name || "group"}`}
                        id={`samples-${group.id}`}
                        errorMessage={invalidSelectedSampleGroupIds.has(group.id) ? "Enter a valid sample quantity." : undefined}
                        className={`matrix-editor-sample-textarea${invalidSelectedSampleGroupIds.has(group.id) ? " is-invalid" : ""}`}
                        disabled={editReadOnly}
                        value={sampleValues[group.id] ?? ""}
                        onFocus={() => {
                          setSelectedGroupId(group.id);
                          setSelectedRowId(null);
                          setContextMenu(null);
                        }}
                        onChange={(value) => {
                          if (!beginEdit()) return;
                          setSampleValues((previous) => ({ ...previous, [group.id]: value }));
                          setSampleMergeNotes((previous) => {
                            const { [group.id]: _removed, ...next } = previous;
                            return next;
                          });
                        }}
                      />
                    </td>
                  ))}
                </tr>
                <tr className="matrix-editor-test-days-row">
                  <td />
                  <td className="matrix-editor-sample-label-cell">Test Days</td>
                  <td />
                  <td />
                  <td />
                  <td />
                  <td />
                  {visibleGroupColumns.map((group) => (
                    <td key={`days-${group.id}`}>
                      {group.isSelected ? `${formatPlanningDays(scheduleCalculation.groupDays[group.id] ?? 0)} d` : ""}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
            {contextMenu && !editReadOnly ? (
              <div
                className="matrix-editor-context-menu"
                style={{ left: contextMenu.x, top: contextMenu.y }}
                onClick={(event) => event.stopPropagation()}
              >
                {contextMenu.kind === "row" ? (
                  <>
                    {contextMenuRow?.isSampleRow ? (
                      <button type="button" onClick={() => runContextAction(() => setRowSampleClassification(contextMenu.rowIndex, false))}>Mark as Test Item</button>
                    ) : (
                      <button type="button" onClick={() => runContextAction(() => setRowSampleClassification(contextMenu.rowIndex, true))}>Mark as Information</button>
                    )}
                    <button type="button" onClick={() => runContextAction(() => insertRow(contextMenu.rowIndex, "above"))}>Insert above</button>
                    <button type="button" onClick={() => runContextAction(() => insertRow(contextMenu.rowIndex, "below"))}>Insert below</button>
                    <button type="button" onClick={() => runContextAction(() => duplicateRow(contextMenu.rowIndex))}>Duplicate row</button>
                    <button
                      type="button"
                      disabled={contextMenu.rowIndex === 0}
                      title={contextMenu.rowIndex === 0 ? "First row cannot move up" : ""}
                      onClick={() => runContextAction(() => moveRow(contextMenu.rowIndex, "up"))}
                    >
                      Move up
                    </button>
                    <button
                      type="button"
                      disabled={contextMenu.rowIndex === editableRows.length - 1}
                      title={contextMenu.rowIndex === editableRows.length - 1 ? "Last row cannot move down" : ""}
                      onClick={() => runContextAction(() => moveRow(contextMenu.rowIndex, "down"))}
                    >
                      Move down
                    </button>
                    <button
                      type="button"
                      disabled={Boolean(contextMenuRow?.sourceRowSnapshotId) || editableRows.length <= 1}
                      title={
                        contextMenuRow?.sourceRowSnapshotId
                          ? "Source test item cannot be deleted"
                          : editableRows.length <= 1
                            ? "At least one test item row is required"
                            : ""
                      }
                      onClick={() => runContextAction(() => deleteRow(contextMenu.rowIndex))}
                    >
                      Delete row
                    </button>
                  </>
                ) : (
                  <>
                    <button type="button" onClick={() => runContextAction(() => insertGroup(contextMenu.groupId, "left"))}>Insert left</button>
                    <button type="button" onClick={() => runContextAction(() => insertGroup(contextMenu.groupId, "right"))}>Insert right</button>
                    <button
                      type="button"
                      onClick={() => runContextAction(() => duplicateGroup(contextMenu.groupId))}
                    >
                      Duplicate group
                    </button>
                    <button
                      type="button"
                      disabled={groupColumns.findIndex((group) => group.id === contextMenu.groupId) === 0}
                      title={groupColumns.findIndex((group) => group.id === contextMenu.groupId) === 0 ? "First group cannot move left" : ""}
                      onClick={() => runContextAction(() => moveGroup(contextMenu.groupId, "left"))}
                    >
                      Move left
                    </button>
                    <button
                      type="button"
                      disabled={groupColumns.findIndex((group) => group.id === contextMenu.groupId) === groupColumns.length - 1}
                      title={groupColumns.findIndex((group) => group.id === contextMenu.groupId) === groupColumns.length - 1 ? "Last group cannot move right" : ""}
                      onClick={() => runContextAction(() => moveGroup(contextMenu.groupId, "right"))}
                    >
                      Move right
                    </button>
                    {contextMenuGroup?.isSourceBacked ? (
                      <button
                        type="button"
                        onClick={() =>
                          runContextAction(() =>
                            contextMenuGroup.isSelected
                              ? deleteGroup(contextMenu.groupId)
                              : includeSourceGroup(contextMenu.groupId)
                          )
                        }
                      >
                        {contextMenuGroup.isSelected ? "Exclude group" : "Include group"}
                      </button>
                    ) : (
                      <button
                        type="button"
                        disabled={groupColumns.length <= 1}
                        title={groupColumns.length <= 1 ? "At least one group column is required" : ""}
                        onClick={() => runContextAction(() => deleteGroup(contextMenu.groupId))}
                      >
                        Delete group
                      </button>
                    )}
                  </>
                )}
              </div>
            ) : null}
          </div>
          <MatrixSchedulePlanningCard
            plan={schedulePlan}
            calculation={scheduleCalculation}
            readOnly={editReadOnly}
            onChange={(nextPlan) => {
              if (editReadOnly || submitting.current) return;
              setScheduleMessage("");
              setSchedulePlan(nextPlan);
            }}
          />
          {revisionDraftActionMessage ? (
            <p className="matrix-editor-revision-draft-message" role="status">
              {revisionDraftActionMessage}
            </p>
          ) : null}
          <MatrixTestPointsEditor
            profile={pointProfile}
            warning={pointProfileWarning}
            overrides={pointOverrides}
            hasCrMatrixStep={hasCrMatrixStep}
            readOnly={editReadOnly}
            onProfileChange={(nextProfile) => { if (!beginEdit()) return; setPointProfile(nextProfile); }}
            onOverridesChange={(nextOverrides) => { if (!beginEdit()) return; setPointOverrides(nextOverrides); }}
            recordActions={standalone ? undefined : {
              ir_dwv: (
                <LlcrCrRecordDownloadAction projectId={projectId} recordType="ir_dwv"
                  getDraftRequest={getLlcrCrDraftRequest} matrixHasPendingChanges={hasMatrixAuthorityChanges} />
              ),
              llcr: (
                <LlcrCrRecordDownloadAction
                  projectId={projectId}
                  recordType="llcr"
                  getDraftRequest={getLlcrCrDraftRequest}
                  matrixHasPendingChanges={hasMatrixAuthorityChanges}
                />
              ),
              cr: (
                <LlcrCrRecordDownloadAction
                  projectId={projectId}
                  recordType="cr"
                  getDraftRequest={getLlcrCrDraftRequest}
                  matrixHasPendingChanges={hasMatrixAuthorityChanges}
                />
              ),
            }}
          />
        </section>

        <MatrixStepWorkspace
          projectId={standalone ? undefined : projectId}
          draft={projection}
          group={selectedGroup}
          groups={visibleGroupColumns}
          onSelect={setSelectedGroupId}
          readOnly={editReadOnly}
          view={{
            groupName: selectedGroup ? selectedGroup.name || "Unnamed" : null,
            itemSectionNotes: selectedGroupItemSectionNotes,
            rows: selectedGroupStepRows,
            sampleNotes: selectedGroupSampleNotes,
            sampleValue: selectedGroupSamplesValue,
            stepNotes: dedupedSelectedGroupStepNotes,
          }}
          onChangeStep={updateStepOutputOverride}
          onChangeSample={(value) => {
            if (!selectedGroup) {
              return;
            }
            if (!beginEdit()) return;
            setSampleValues((previous) => ({ ...previous, [selectedGroup.id]: value }));
            setSampleMergeNotes((previous) => {
              const { [selectedGroup.id]: _removed, ...next } = previous;
              return next;
            });
          }}
        />
      </section>
      </div>
      <footer
        aria-label="Matrix editor completion actions"
        className="matrix-editor-completion-dock"
      >
        {!standalone && !currentPlan && <span className="mx-revision">{activeConfirmedRevision ? "v" + activeConfirmedRevision : "Draft"}</span>}
        <span aria-live="polite" role={confirmActiveState === "error" ? "alert" : undefined}>{checking ? "Checking revision…" : standalone ? "Planning session — export files to keep a copy." : completionStatusMessage}</span>
        <ActionBar label="Matrix decision" className="matrix-editor-completion-actions">
          {!standalone && !isLifecycleReadonly && (savedEditorDraftId || hasUnsavedChanges) &&
            <ActionButton variant="quiet" disabled={checking || isPublishBusy}
              onClick={() => void draftPersistence.cancel()}>Discard draft</ActionButton>}
          <ActionButton variant="primary" icon={standalone ? "arrow-right" : "save"} busy={checking || confirming}
            disabled={!canPublishActiveMatrix}
            title={publishDisabledReason || undefined}
            type="button"
            onClick={() => void onConfirmMatrix()}
          >
            {standalone ? "Fee Evaluation" : confirming ? "Confirming..." : "Confirm Matrix"}
          </ActionButton>
        </ActionBar>
      </footer>
      {review && <MatrixRevisionReview impact={review} cancel={() => setReview(null)}
        disabled={!canPublishActiveMatrix} confirm={() => void onConfirmMatrix(review)} />}
      {conditionChange && <MatrixConditionDecision change={conditionChange} cancel={() => setConditionChange(null)}
        disabled={!canPublishActiveMatrix} confirm={action => void onConfirmMatrix(undefined, action)} />}
    </section>
  );
}

function schedulePlanWithLegacyValues(
  current: MatrixSchedulePlan,
  workspace: ProjectScheduleWorkspace
): MatrixSchedulePlan {
  const revision = workspace.confirmed_revision;
  if (!revision) return current;
  return {
    postTestBufferDays: revision.post_test_buffer_days,
    sampleReceivedDate: current.sampleReceivedDate,
    plannedTestStartDate: revision.test_start_date,
    plannedTestCompleteDate: revision.test_complete_date,
    estimatedCompletionDate: revision.estimated_completion_date,
  };
}

function schedulePlanWithMissingDatesFrom(
  current: MatrixSchedulePlan,
  fallback: MatrixSchedulePlan,
): MatrixSchedulePlan {
  return {
    postTestBufferDays: current.postTestBufferDays,
    sampleReceivedDate: current.sampleReceivedDate || fallback.sampleReceivedDate,
    plannedTestStartDate: current.plannedTestStartDate || fallback.plannedTestStartDate,
    plannedTestCompleteDate: current.plannedTestCompleteDate || fallback.plannedTestCompleteDate,
    estimatedCompletionDate: current.estimatedCompletionDate || fallback.estimatedCompletionDate,
  };
}

function describeLegacySchedule(plan: MatrixSchedulePlan): string {
  return `buffer ${plan.postTestBufferDays || "0"} days, planned start ${plan.plannedTestStartDate}, test complete ${plan.plannedTestCompleteDate}, estimated completion ${plan.estimatedCompletionDate}`;
}

function sameScheduleFields(left: MatrixSchedulePlan, right: MatrixSchedulePlan): boolean {
  return left.postTestBufferDays === right.postTestBufferDays &&
    left.plannedTestStartDate === right.plannedTestStartDate &&
    left.plannedTestCompleteDate === right.plannedTestCompleteDate &&
    left.estimatedCompletionDate === right.estimatedCompletionDate;
}
