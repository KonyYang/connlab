import { SaveMaterialsDialog } from "../features/intake/SaveMaterialsDialog";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type ReactElement
} from "react";
import {
  ApiRequestError,
  createManualIntake,
  ensureNewProjectApplicationDraft,
  getIntakeCaseReview,
  getIntakePackageDetail,
  getNewProjectCompletionOptions,
  getIntakePrecheckLookupOptions,
  importDirectWordApplicationForm,
  importMsgPackage,
  downloadIntakeAsset,
  selectIntakeApplicationForm,
  updateIntakeCaseReviewFields,
  uploadEmailPackageApplicationForm,
  validateIntakeAssetApplicationForm,
  type DraftDuplicateAction,
  type DraftDuplicateCheck,
  type IntakeCaseReview,
  type IntakePackageDetail,
  type IntakePackageImport,
  type IntakePrecheckLookupOptions,
  type IntakeAsset,
  type NewProjectCompletionOptions
} from "../api/client";
import { NewProjectApplicationEditor } from "../features/new-project/NewProjectApplicationEditor";
import { NewProjectCompletionDock } from "../features/new-project/NewProjectCompletionDock";
import { LocalLtrDuplicateConflictPanel } from "../features/new-project/LocalLtrDuplicateConflictPanel";
import { SpecifiedLtrWorkbookAuthorityPreviewPanel } from "../features/new-project/SpecifiedLtrWorkbookAuthorityPreviewPanel";
import { buildNewProjectRequiredState, buildSetupRequiredActions } from "../features/new-project/newProjectRequiredState";
import {
  NewProjectSetupConfirmationPanel,
  type NewProjectSetupConfirmationValues
} from "../features/new-project/NewProjectSetupConfirmationPanel";
import { useNewProjectCompletion } from "../features/new-project/useNewProjectCompletion";
import { AttachmentList } from "../features/intake/AttachmentList";
import { IntakeSourcePanel } from "../features/intake/IntakeSourcePanel";
import {
  EMPTY_INTAKE_SESSION,
  type IntakeSessionState
} from "../features/intake/intakeSession";
import {
  buildAttachmentViewModels,
  isWordAsset,
  type IntakeAttachmentViewModel,
  visibleIntakeAttachments
} from "../features/intake/intakeSelectors";
import {
  emptyPrecheckRequestedTestingRow,
  emptyPrecheckSampleRow,
  PRECHECK_PROJECT_FIELDS,
  type PrecheckRequestedTestingRow,
  type PrecheckSampleRow
} from "../features/precheck/precheckFieldConfig";
import {
  editableValue,
  fieldsWithLookupOptions,
  normalizedRequestedTestingRows,
  normalizedSampleRows,
  preferredCaseId,
  requestedTestingText
} from "../features/precheck/precheckReviewSelectors";
import "../intake-case-review.css";
import "../intake-inbox.css";
import { bootstrapCurrentProfile, useCurrentProfile } from '../currentUser';

type IntakeInboxPageProps = {
  session: IntakeSessionState;
  onSessionChange: (session: IntakeSessionState) => void;
  onExit: () => void;
  onInteractionLockChange?: (reason: string | null) => void;
  onProjectCreated: (projectId: string) => void;
};

type DuplicateImportState = {
  check: DraftDuplicateCheck;
  packageId: string;
  asset?: IntakeAsset | null;
  supplementalFile?: File;
};

type DuplicateDecisionMemo = {
  caseId: string;
  assetId: string | null;
  action: DraftDuplicateAction;
};

type LocalDuplicateCancelSnapshot = {
  session: IntakeSessionState;
  review: IntakeCaseReview | null;
  selectedCaseId: string | null;
  fieldValues: Record<string, string>;
  sampleRows: PrecheckSampleRow[];
  requestedTestingRows: PrecheckRequestedTestingRow[];
  setupValues: NewProjectSetupConfirmationValues;
  leaderDefaultAssigned: boolean;
  leaderTouched: boolean;
  importMessage: string | null;
};

export function IntakeInboxPage({
  session,
  onInteractionLockChange,
  onSessionChange,
  onProjectCreated
}: IntakeInboxPageProps): ReactElement {
  const localProfile = useCurrentProfile();
  const msgInputRef = useRef<HTMLInputElement | null>(null);
  const wordInputRef = useRef<HTMLInputElement | null>(null);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [duplicateDraft, setDuplicateDraft] = useState<DuplicateImportState | null>(null);
  const [lastDuplicateDecision, setLastDuplicateDecision] = useState<DuplicateDecisionMemo | null>(null);
  const [hasDraftEditsSinceDecision, setHasDraftEditsSinceDecision] = useState(false);
  const [resolvingDuplicateAction, setResolvingDuplicateAction] = useState<string | null>(null);
  const [review, setReview] = useState<IntakeCaseReview | null>(null);
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);
  const [editorLoading, setEditorLoading] = useState(false);
  const [editorError, setEditorError] = useState<string | null>(null);
  const [unmatchedEmail, setUnmatchedEmail] = useState<{ packageId: string; unreadable: string[] } | null>(null);
  const [lookupOptions, setLookupOptions] = useState<IntakePrecheckLookupOptions | null>(null);
  const [lookupError, setLookupError] = useState<string | null>(null);
  const [fieldValues, setFieldValues] = useState<Record<string, string>>({});
  const [sampleRows, setSampleRows] = useState<PrecheckSampleRow[]>([emptyPrecheckSampleRow()]);
  const [requestedTestingRows, setRequestedTestingRows] = useState<PrecheckRequestedTestingRow[]>([
    emptyPrecheckRequestedTestingRow()
  ]);
  const [autoSaveError, setAutoSaveError] = useState<string | null>(null);
  const [importingAssetId, setImportingAssetId] = useState<string | null>(null);
  const [importMessage, setImportMessage] = useState<string | null>(null);
  const [importVersion, setImportVersion] = useState(0);
  const [setupOptions, setSetupOptions] = useState<NewProjectCompletionOptions | null>(null);
  const [setupValues, setSetupValues] = useState<NewProjectSetupConfirmationValues>({
    ltrMode: "auto",
    specifiedLtrNumber: "",
    testItem: "",
    sampleDescription: "",
    testTypeInSheet: "",
    projectLeader: "",
    labPerformingTests: "Dongguan"
  });
  const [completionSetupError, setCompletionSetupError] = useState<string | null>(null);
  const [materialsOpen, setMaterialsOpen] = useState(false);

  const fieldValuesRef = useRef<Record<string, string>>({});
  const sampleRowsRef = useRef<PrecheckSampleRow[]>([]);
  const requestedTestingRowsRef = useRef<PrecheckRequestedTestingRow[]>([]);
  const setupValuesRef = useRef<NewProjectSetupConfirmationValues>(setupValues);
  const leaderDefaultAssigned = useRef(false);
  const leaderTouched = useRef(false);
  const defaultProjectLeader = localProfile.profile?.display_name
    ?? (localProfile.loaded ? setupOptions?.default_project_leader ?? '' : '');
  useEffect(() => { void bootstrapCurrentProfile(); }, []);
  const localDuplicateCancelSnapshotRef = useRef<LocalDuplicateCancelSnapshot | null>(null);
  const { packageImport, selectedAssetId, sourceMode, directWordName } = session;
  useEffect(() => { setDuplicateDraft(null); }, [packageImport?.package_id]);
  const visibleAttachmentAssets = useMemo(
    () => visibleIntakeAttachments(packageImport),
    [packageImport]
  );
  const wordAttachments = useMemo(
    () => visibleAttachmentAssets.filter(isWordAsset),
    [visibleAttachmentAssets]
  );
  const attachmentViewModels = useMemo(
    () => buildAttachmentViewModels(visibleAttachmentAssets, selectedAssetId),
    [selectedAssetId, visibleAttachmentAssets]
  );
  const activeCase = useMemo(() => {
    if (!review) {
      return null;
    }
    return review.cases.find((item) => item.case_id === selectedCaseId) ?? review.cases[0] ?? null;
  }, [review, selectedCaseId]);
  const preserveBlankLeader = leaderTouched.current
    || Object.prototype.hasOwnProperty.call(activeCase?.project_setup ?? {}, 'project_leader');
  const projectFields = useMemo(
    () => fieldsWithLookupOptions(PRECHECK_PROJECT_FIELDS, lookupOptions),
    [lookupOptions]
  );
  const requiredState = useMemo(
    () => buildNewProjectRequiredState(projectFields, activeCase?.fields ?? [], fieldValues, sampleRows, requestedTestingRows),
    [activeCase, fieldValues, projectFields, requestedTestingRows, sampleRows]
  );
  const setupActions = useMemo(() => buildSetupRequiredActions(setupValues), [setupValues]);
  const setupMissingKeys = new Set(setupActions.map(({ key }) => key));
  const requiredActions = [...setupActions, ...requiredState.actions];
  const {
    complete: completeProject,
    completionError,
    completionLoading,
    completionResult,
    specifiedLtrWorkbookPreview,
    localDuplicateConflict,
    duplicateConfirming,
    clearSpecifiedLtrWorkbookPreview,
    confirmSpecifiedLtrWorkbookPreview,
    clearLocalDuplicateConflict,
    confirmDuplicateResolution
  } = useNewProjectCompletion({
    activeCase,
    resetKey: `${packageImport?.package_id ?? ""}:${selectedAssetId ?? ""}`,
    setupValues,
    onCompleted: (projectId) => {
      onSessionChange(EMPTY_INTAKE_SESSION);
      onProjectCreated(projectId);
    }
  });
  const ltrApplyBusy = completionLoading;
  const ltrApplyBusyReason = "Applying LTR number. Keep this page open.";
  const importPausedReason = "Applying LTR number. Import is paused.";
  const displayedCompletionError = completionError ?? completionSetupError;
  const specifiedLtrPreviewActive = Boolean(specifiedLtrWorkbookPreview);
  const localDuplicateActive = Boolean(localDuplicateConflict);
  const intakeInteractionLocked =
    ltrApplyBusy || localDuplicateActive || specifiedLtrPreviewActive;
  const preparingSource = editorLoading || importing || Boolean(importingAssetId) || Boolean(resolvingDuplicateAction);
  const intakeInteractionLockedReason = specifiedLtrPreviewActive
    ? "Confirm or close the LTR workbook preview before continuing."
    : localDuplicateActive
    ? "Resolve the local LTR conflict before continuing."
    : ltrApplyBusyReason;
  const importInteractionLockedReason = specifiedLtrPreviewActive
    ? "Confirm or close the LTR workbook preview before importing another request."
    : localDuplicateActive
    ? "Resolve the local LTR conflict before importing another request."
    : importPausedReason;
  const completionDisabled =
    editorLoading
    || completionLoading
    || Boolean(completionError)
    || specifiedLtrPreviewActive
    || localDuplicateActive
    || Boolean(activeCase?.confirmed_project_id)
    || requiredActions.length > 0;

  useEffect(() => {
    if (!localDuplicateConflict) {
      localDuplicateCancelSnapshotRef.current = null;
      return;
    }
    if (localDuplicateCancelSnapshotRef.current) {
      return;
    }
    localDuplicateCancelSnapshotRef.current = {
      session: { ...session },
      review,
      selectedCaseId,
      fieldValues: { ...fieldValues },
      sampleRows: cloneRows(sampleRows),
      requestedTestingRows: cloneRows(requestedTestingRows),
      setupValues: { ...setupValues },
      leaderDefaultAssigned: leaderDefaultAssigned.current,
      leaderTouched: leaderTouched.current,
      importMessage
    };
  }, [
    fieldValues,
    importMessage,
    localDuplicateConflict,
    requestedTestingRows,
    review,
    sampleRows,
    selectedCaseId,
    session,
    setupValues
  ]);

  function restoreLocalDuplicateSnapshot(): void {
    const snapshot = localDuplicateCancelSnapshotRef.current;
    if (!snapshot) {
      return;
    }

    setReview(snapshot.review);
    setSelectedCaseId(snapshot.selectedCaseId);
    setFieldValues(snapshot.fieldValues);
    setSampleRows(snapshot.sampleRows);
    setRequestedTestingRows(snapshot.requestedTestingRows);
    setSetupValues(snapshot.setupValues);
    setImportMessage(snapshot.importMessage);
    fieldValuesRef.current = snapshot.fieldValues;
    sampleRowsRef.current = snapshot.sampleRows;
    requestedTestingRowsRef.current = snapshot.requestedTestingRows;
    setupValuesRef.current = snapshot.setupValues;
    leaderDefaultAssigned.current = snapshot.leaderDefaultAssigned;
    leaderTouched.current = snapshot.leaderTouched;
    setCompletionSetupError(null);
    onSessionChange(snapshot.session);
    localDuplicateCancelSnapshotRef.current = null;
  }

  function openExistingDuplicateProject(projectId: string): void {
    clearLocalDuplicateConflict();
    restoreLocalDuplicateSnapshot();
    window.location.assign(`/projects/${encodeURIComponent(projectId)}`);
  }

  function handleLocalDuplicateCancel(): void {
    clearLocalDuplicateConflict();
    restoreLocalDuplicateSnapshot();
  }

  useEffect(() => {
    onInteractionLockChange?.(intakeInteractionLocked ? intakeInteractionLockedReason : null);
    return () => onInteractionLockChange?.(null);
  }, [intakeInteractionLocked, intakeInteractionLockedReason, onInteractionLockChange]);
  const importedFormDisplayName = useMemo(() => {
    if (!packageImport) {
      return null;
    }
    if (importMessage) {
      return importMessage;
    }
    if (!session.selectedWordAssetId) {
      return null;
    }
    const selectedFormAsset = packageImport.assets.find(
      (asset) => asset.asset_id === session.selectedWordAssetId
    );
    return selectedFormAsset?.original_name ?? null;
  }, [importMessage, packageImport, session.selectedWordAssetId]);
  const setupChanged = activeCase
    ? stableSetupJson(projectSetupPayload(setupValues, preserveBlankLeader))
      !== stableSetupJson(activeCase.project_setup ?? {})
    : false;
  const draftChanged = activeCase
    ? activeCase.fields.some((field) => fieldValues[field.key] !== editableValue(field.value))
      || JSON.stringify(sampleRows) !== JSON.stringify(normalizedSampleRows(activeCase.sample_rows))
      || JSON.stringify(requestedTestingRows)
        !== JSON.stringify(normalizedRequestedTestingRows(activeCase.requested_testing_rows))
      || setupChanged
    : false;
  useEffect(() => {
    let active = true;
    async function loadLookupOptions(): Promise<void> {
      setLookupError(null);
      try {
        const nextOptions = await getIntakePrecheckLookupOptions();
        if (active) {
          setLookupOptions(nextOptions);
        }
      } catch (error) {
        if (active) {
          setLookupError(error instanceof Error ? error.message : "Unable to load lookup options.");
        }
      }
    }
    void loadLookupOptions();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    async function loadCompletionOptions(): Promise<void> {
      try {
        const options = await getNewProjectCompletionOptions();
        if (!active) {
          return;
        }
        setSetupOptions(options);
      } catch (error) {
        if (active) {
          setCompletionSetupError(
            error instanceof Error ? error.message : "Unable to load project setup options."
          );
        }
      }
    }
    void loadCompletionOptions();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!packageImport) {
      setReview(null);
      setSelectedCaseId(null);
      setHasDraftEditsSinceDecision(false);
      return;
    }
    const packageId = packageImport.package_id;
    const isEmailPackage = packageImport.source_type === "outlook_msg";
    if (session.selectedPrecheckCaseId) {
      let cancelled = false;
      async function loadSelectedReview(): Promise<void> {
        setEditorLoading(true);
        setEditorError(null);
        try {
          const nextReview = await getIntakeCaseReview(packageId);
          if (!cancelled) {
            const nextSelectedCaseId = preferredCaseId(
              nextReview,
              session.selectedPrecheckCaseId,
              selectedCaseId
            );
            const nextSelectedCase = nextReview.cases.find(
              (item) => item.case_id === nextSelectedCaseId
            );
            if (nextSelectedCase?.confirmed_project_id) {
              setReview(null);
              setSelectedCaseId(null);
              onSessionChange({
                ...session,
                selectedPrecheckCaseId: null,
                selectedWordAssetId: null
              });
              return;
            }
            setReview(nextReview);
            setSelectedCaseId(nextSelectedCaseId);
          }
        } catch (error) {
          if (!cancelled) {
            setReview(null);
            setEditorError(
              error instanceof Error ? error.message : "Unable to load the selected application draft."
            );
          }
        } finally {
          if (!cancelled) setEditorLoading(false);
        }
      }
      void loadSelectedReview();
      return () => {
        cancelled = true;
      };
    }
    if (isEmailPackage && wordAttachments.length > 0 && !session.selectedWordAssetId) {
      let cancelled = false;
      async function selectFirstRecognizedForm(): Promise<void> {
        setEditorLoading(true);
        setEditorError(null);
        setReview(null);
        setSelectedCaseId(null);
        setUnmatchedEmail(null);
        const unreadable: string[] = [];
        let candidate: IntakeAsset | undefined;
        try {
          for (const attachment of wordAttachments) {
            candidate = attachment;
            const result = await validateIntakeAssetApplicationForm(attachment.asset_id);
            if (cancelled) return;
            if (!result.eligible) {
              if (result.reason_code === "word_header_unreadable") unreadable.push(attachment.original_name);
              continue;
            }
            const selection = await selectIntakeApplicationForm(packageId, attachment.asset_id);
            if (!cancelled) {
              await applySelectedDraft(selection, attachment.original_name, () => !cancelled);
            }
            return;
          }
          setUnmatchedEmail({ packageId, unreadable });
        } catch (error) {
          if (!cancelled && candidate) {
            const duplicate = draftDuplicateConflictFromError(error);
            if (duplicate) {
              const reused = await tryResolveDuplicateWithMemo(
                duplicate,
                packageId,
                candidate,
                candidate.original_name,
                () => !cancelled
              );
              if (reused || cancelled) {
                return;
              }
              setDuplicateDraft({
                check: duplicate,
                packageId,
                asset: candidate
              });
              onSessionChange({
                ...session,
                selectedAssetId: candidate.asset_id
              });
            } else {
              const reason = error instanceof Error ? error.message : "Please retry the import.";
              setEditorError(`Could not import ${candidate.original_name}. ${reason}`);
            }
          }
        } finally {
          if (!cancelled) setEditorLoading(false);
        }
      }
      void selectFirstRecognizedForm();
      return () => {
        cancelled = true;
      };
    }
    let cancelled = false;
    async function prepareEditor(): Promise<void> {
      setEditorLoading(true);
      setEditorError(null);
      try {
        const draft = await ensureNewProjectApplicationDraft(packageId);
        const nextReview = await getIntakeCaseReview(packageId);
        if (!cancelled) {
          if (isEmailPackage && !draft.selected_form_asset_id) {
            setUnmatchedEmail({ packageId, unreadable: [] });
          }
          setReview(nextReview);
          setSelectedCaseId((current) =>
            preferredCaseId(nextReview, session.selectedPrecheckCaseId ?? draft.case_id, current)
          );
          onSessionChange({
            ...session,
            selectedPrecheckCaseId: draft.case_id,
            selectedWordAssetId: draft.selected_form_asset_id ?? session.selectedWordAssetId
          });
        }
      } catch (error) {
        const duplicate = draftDuplicateConflictFromError(error);
        if (!cancelled) {
          if (duplicate) {
            const reused = await tryResolveDuplicateWithMemo(
              duplicate,
              packageId,
              null,
              null,
              () => !cancelled
            );
            if (reused || cancelled) {
              return;
            }
            setDuplicateDraft({ check: duplicate, packageId });
            setReview(null);
            setEditorError(null);
          } else {
            setReview(null);
            setEditorError(
              error instanceof Error ? error.message : "Unable to prepare the application editor."
            );
          }
        }
      } finally {
        if (!cancelled) setEditorLoading(false);
      }
    }
    void prepareEditor();
    return () => {
      cancelled = true;
    };
  }, [
    wordAttachments,
    packageImport?.package_id,
    packageImport?.source_type,
    session.selectedPrecheckCaseId ? selectedCaseId : null,
    session.selectedPrecheckCaseId,
    session.selectedWordAssetId
  ]);

  useEffect(() => {
    if (!activeCase) {
      setFieldValues({});
      fieldValuesRef.current = {};
      sampleRowsRef.current = [];
      requestedTestingRowsRef.current = [];
      const nextSetupValues = emptySetupValues(defaultProjectLeader);
      leaderDefaultAssigned.current = Boolean(nextSetupValues.projectLeader);
      leaderTouched.current = false;
      setSetupValues(nextSetupValues);
      setupValuesRef.current = nextSetupValues;
      return;
    }
    const nextFieldValues = Object.fromEntries(
      activeCase.fields.map((field) => [field.key, editableValue(field.value)])
    );
    const nextSampleRows = normalizedSampleRows(activeCase.sample_rows);
    const nextRequestedTestingRows = normalizedRequestedTestingRows(activeCase.requested_testing_rows);
    setFieldValues(nextFieldValues);
    setSampleRows(nextSampleRows);
    setRequestedTestingRows(nextRequestedTestingRows);
    const nextSetupValues = setupValuesFromProjectSetup(
      activeCase.project_setup,
      activeCase.confirmed_project_id || activeCase.base_editing_frozen ? '' : defaultProjectLeader
    );
    leaderDefaultAssigned.current = Object.prototype.hasOwnProperty.call(activeCase.project_setup ?? {}, 'project_leader')
      || Boolean(activeCase.confirmed_project_id || activeCase.base_editing_frozen || nextSetupValues.projectLeader);
    leaderTouched.current = false;
    fieldValuesRef.current = nextFieldValues;
    sampleRowsRef.current = nextSampleRows;
    requestedTestingRowsRef.current = nextRequestedTestingRows;
    setupValuesRef.current = nextSetupValues;
    setSetupValues(nextSetupValues);
    setAutoSaveError(null);
  }, [activeCase?.case_id, importVersion]);

  useEffect(() => {
    // Only finish assigning a new draft's initial default. Profile/options refreshes never reset the form.
    if (leaderDefaultAssigned.current || leaderTouched.current || !defaultProjectLeader
      || activeCase?.confirmed_project_id || activeCase?.base_editing_frozen) return;
    leaderDefaultAssigned.current = true;
    const next = { ...setupValuesRef.current, projectLeader: defaultProjectLeader };
    setupValuesRef.current = next;
    setSetupValues(next);
  }, [defaultProjectLeader, activeCase?.case_id, importVersion]);

  useEffect(() => {
    if (!activeCase || activeCase.base_editing_frozen || !draftChanged) {
      return;
    }
    setAutoSaveError(null);
    const timeoutId = window.setTimeout(() => {
      updateIntakeCaseReviewFields(activeCase.case_id, {
        fields: {
          ...fieldValuesRef.current,
          requested_testing: requestedTestingText(requestedTestingRowsRef.current)
        },
        sample_rows: sampleRowsRef.current,
        requested_testing_rows: requestedTestingRowsRef.current,
        project_setup: projectSetupPayload(setupValuesRef.current, preserveBlankLeader)
      })
        .then((updatedCase) => {
          setReview((current) =>
            current
              ? {
                  ...current,
                  cases: current.cases.map((item) =>
                    item.case_id === updatedCase.case_id ? updatedCase : item
                  )
                }
              : current
          );
        })
        .catch((error: unknown) => {
          setAutoSaveError(error instanceof Error ? error.message : "Unable to save draft edits.");
        });
    }, 700);
    return () => window.clearTimeout(timeoutId);
  }, [activeCase, draftChanged, fieldValues, requestedTestingRows, sampleRows, setupValues]);

  async function handleMsgFileChange(event: ChangeEvent<HTMLInputElement>): Promise<void> {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (intakeInteractionLocked) return;
    if (!file) return;
    setImporting(true);
    setImportError(null);
    setDuplicateDraft(null);
    setLastDuplicateDecision(null);
    setHasDraftEditsSinceDecision(false);
    setImportMessage(null);
    try {
      const imported = await importMsgPackage(file);
      applyImportedMsgPackage(imported);
    } catch (error) {
      onSessionChange(EMPTY_INTAKE_SESSION);
      setImportError(error instanceof Error ? error.message : "Import failed.");
    } finally {
      setImporting(false);
    }
  }

  async function handleResolveDuplicateDraft(action: DraftDuplicateAction): Promise<void> {
    if (intakeInteractionLocked) {
      return;
    }
    if (!duplicateDraft) {
      return;
    }
    setResolvingDuplicateAction(action);
    setImportError(null);
    try {
      const resolution = { action, caseId: duplicateDraft.check.existing_case_id };
      if (duplicateDraft.supplementalFile) {
        const selection = await uploadEmailPackageApplicationForm(
          duplicateDraft.packageId, duplicateDraft.supplementalFile, resolution
        );
        await applySelectedDraft(selection, duplicateDraft.supplementalFile.name);
      } else if (duplicateDraft.asset) {
        const selection = await selectIntakeApplicationForm(
          duplicateDraft.packageId,
          duplicateDraft.asset.asset_id,
          true,
          resolution
        );
        await applySelectedDraft(selection, duplicateDraft.asset.original_name);
      } else {
        const draft = await ensureNewProjectApplicationDraft(duplicateDraft.packageId, resolution);
        await applyPreparedDraft(draft);
      }
      setLastDuplicateDecision(duplicateDraft.supplementalFile ? null : {
        caseId: duplicateDraft.check.existing_case_id,
        assetId: duplicateDraft.asset?.asset_id ?? null,
        action,
      });
      setHasDraftEditsSinceDecision(false);
      setDuplicateDraft(null);
    } catch (error) {
      const duplicate = draftDuplicateConflictFromError(error);
      if (duplicate) {
        setDuplicateDraft({ ...duplicateDraft, check: duplicate });
      }
      setImportError(error instanceof Error ? error.message : "Import failed.");
    } finally {
      setResolvingDuplicateAction(null);
    }
  }

  function applyImportedMsgPackage(imported: IntakePackageImport): void {
    onSessionChange({
      packageImport: imported,
      selectedAssetId: null,
      selectedWordAssetId: null,
      selectedPrecheckCaseId: null,
      sourceMode: "msg",
      directWordName: null
    });
  }

  async function applyPreparedDraft(
    draft: { package_id: string; case_id: string; selected_form_asset_id?: string | null },
    isCurrent = () => true
  ): Promise<void> {
    const detail = await getIntakePackageDetail(draft.package_id);
    const refreshed = packageDetailToImport(detail, packageImport);
    const nextReview = await getIntakeCaseReview(draft.package_id);
    if (!isCurrent()) return;
    setDuplicateDraft(null);
    setHasDraftEditsSinceDecision(false);
    setReview(nextReview);
    setSelectedCaseId(draft.case_id);
    onSessionChange({
      packageImport: refreshed,
      selectedAssetId: draft.selected_form_asset_id ?? refreshed.assets[0]?.asset_id ?? null,
      selectedWordAssetId: draft.selected_form_asset_id ?? null,
      selectedPrecheckCaseId: draft.case_id,
      sourceMode: refreshed.source_type === "direct_application_form" ? "word" : "msg",
      directWordName: null
    });
  }

  async function handleManualApplication(): Promise<void> {
    if (preparingSource || intakeInteractionLocked || importing) return;
    setImporting(true);
    setImportError(null);
    try {
      const draft = packageImport
        ? await ensureNewProjectApplicationDraft(packageImport.package_id)
        : await createManualIntake({});
      await applyPreparedDraft(draft);
    } catch (error) {
      const duplicate = draftDuplicateConflictFromError(error);
      if (duplicate && packageImport) {
        setDuplicateDraft({ check: duplicate, packageId: packageImport.package_id });
      } else {
        setImportError(error instanceof Error ? error.message : "Unable to start a manual application.");
      }
    } finally {
      setImporting(false);
    }
  }

  async function applySelectedDraft(
    selection: { package_id: string; case_id: string; selected_form_asset_id: string },
    importMessageText: string,
    isCurrent = () => true
  ): Promise<void> {
    const detail = await getIntakePackageDetail(selection.package_id);
    const refreshed = packageDetailToImport(detail, packageImport);
    const nextReview = await getIntakeCaseReview(selection.package_id);
    if (!isCurrent()) return;
    setDuplicateDraft(null);
    setHasDraftEditsSinceDecision(false);
    setReview(nextReview);
    setSelectedCaseId(selection.case_id);
    setImportMessage(importMessageText);
    setUnmatchedEmail(null);
    setImportVersion((current) => current + 1);
    onSessionChange({
      packageImport: refreshed,
      selectedAssetId: selection.selected_form_asset_id,
      selectedWordAssetId: selection.selected_form_asset_id,
      selectedPrecheckCaseId: selection.case_id,
      sourceMode: refreshed.source_type === "outlook_msg" ? "msg" : "word",
      directWordName: null
    });
  }

  async function handleDirectWordChange(event: ChangeEvent<HTMLInputElement>): Promise<void> {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (intakeInteractionLocked) return;
    if (!file) return;
    setImporting(true);
    setImportError(null);
    setDuplicateDraft(null);
    setLastDuplicateDecision(null);
    setHasDraftEditsSinceDecision(false);
    setImportMessage(null);
    try {
      if (packageImport?.source_type === "outlook_msg") {
        const selection = await uploadEmailPackageApplicationForm(packageImport.package_id, file);
        await applySelectedDraft(selection, file.name);
      } else {
        const imported = await importDirectWordApplicationForm(file);
        onSessionChange({
          packageImport: imported,
          selectedAssetId: imported.assets[0]?.asset_id ?? null,
          selectedWordAssetId: null,
          selectedPrecheckCaseId: null,
          sourceMode: "word",
          directWordName: file.name
        });
      }
    } catch (error) {
      const duplicate = draftDuplicateConflictFromError(error);
      if (duplicate && packageImport?.source_type === "outlook_msg") {
        setDuplicateDraft({ check: duplicate, packageId: packageImport.package_id, supplementalFile: file });
      } else {
        if (!packageImport) onSessionChange(EMPTY_INTAKE_SESSION);
        setImportError(error instanceof Error ? error.message : "Application form upload failed.");
      }
    } finally {
      setImporting(false);
    }
  }

  async function handleImportApplicationForm(asset: IntakeAsset): Promise<void> {
    if (intakeInteractionLocked) {
      return;
    }
    if (!packageImport) {
      return;
    }

    // Guard only when the loaded review case is already bound to this form asset.
    // selectedAssetId alone can reflect attachment focus before the review has changed.
    if (activeCase?.selected_form_asset_id === asset.asset_id) {
      console.info("[IntakeInbox] Asset already selected, skipping redundant import", {
        assetId: asset.asset_id,
        assetName: asset.original_name
      });
      return;
    }

    setImportingAssetId(asset.asset_id);
    setImportError(null);
    setDuplicateDraft(null);
    setImportMessage(null);
    try {
      const selection = await selectIntakeApplicationForm(packageImport.package_id, asset.asset_id, true);
      await applySelectedDraft(selection, asset.original_name);
    } catch (error) {
      const duplicate = draftDuplicateConflictFromError(error);
      if (duplicate) {
        const reused = await tryResolveDuplicateWithMemo(
          duplicate,
          packageImport.package_id,
          asset,
          asset.original_name
        );
        if (reused) {
          return;
        }
        setDuplicateDraft({ check: duplicate, packageId: packageImport.package_id, asset });
        setImportError(null);
      } else {
        setImportError(error instanceof Error ? error.message : "Application form import failed.");
      }
    } finally {
      setImportingAssetId(null);
    }
  }

  async function handleOpenAttachment(attachment: IntakeAttachmentViewModel): Promise<void> {
    if (intakeInteractionLocked) {
      return;
    }
    try {
      const blob = await downloadIntakeAsset(attachment.asset.asset_id);
      const objectUrl = window.URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = attachment.asset.original_name;
      link.rel = "noopener";
      link.style.display = "none";
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => window.URL.revokeObjectURL(objectUrl), 0);
    } catch (error) {
      setImportError(error instanceof Error ? error.message : "Attachment download failed.");
    }
  }

  return (
    <section className="intake-workflow new-project-single-page">
      <div className="new-project-single-grid">
        <aside className="intake-left-stack">
          <IntakeSourcePanel
            directWordName={directWordName}
            importError={importError}
            importing={importing}
            interactionLocked={intakeInteractionLocked || preparingSource}
            interactionLockedReason={intakeInteractionLocked ? importInteractionLockedReason : "Preparing the application draft."}
            msgInputRef={msgInputRef}
            packageImport={packageImport}
            sourceMode={sourceMode}
            wordInputRef={wordInputRef}
            onDirectWordChange={(event) => void handleDirectWordChange(event)}
            onMsgFileChange={(event) => void handleMsgFileChange(event)}
            onSelectSourceMode={(mode) => {
              if (!intakeInteractionLocked) {
                onSessionChange({ ...session, sourceMode: mode });
              }
            }}
          />
          <AttachmentList
            attachments={attachmentViewModels}
            disabled={intakeInteractionLocked || preparingSource}
            disabledReason={intakeInteractionLocked ? intakeInteractionLockedReason : "Preparing the application draft."}
            duplicateDraft={duplicateDraft?.check ?? null}
            importingAssetId={importingAssetId}
            packageLoaded={Boolean(packageImport)}
            resolvingDuplicateAction={resolvingDuplicateAction}
            onDuplicateAction={(action) => void handleResolveDuplicateDraft(action)}
            onDismissDuplicate={duplicateDraft?.supplementalFile ? () => setDuplicateDraft(null) : undefined}
            onImport={(attachment) => void handleImportApplicationForm(attachment.asset)}
            onOpen={(attachment) => void handleOpenAttachment(attachment)}
            onSelect={(attachment) => {
              if (intakeInteractionLocked) {
                return;
              }
              setDuplicateDraft(null);
              onSessionChange({
                ...session,
                selectedAssetId: attachment.asset.asset_id
              });
            }}
          />
          <NewProjectSetupConfirmationPanel
            disabled={
              localDuplicateActive ||
              specifiedLtrPreviewActive ||
              completionLoading ||
              editorLoading ||
              Boolean(activeCase?.confirmed_project_id)
            }
            missingKeys={setupMissingKeys}
            testTypeInSheetOptions={setupOptions?.test_type_in_sheet_options ?? []}
            values={setupValues}
              onChange={(values) => {
      if (values.projectLeader !== setupValuesRef.current.projectLeader) leaderTouched.current = true;
      setSetupValues(values);
      setupValuesRef.current = values;
      setHasDraftEditsSinceDecision(true);
      setCompletionSetupError(null);
    }}
          />
        </aside>

        <main className="new-project-editor-stack">
          {editorLoading ? (
            <section className="new-project-editor-panel new-project-editor-empty">
              <strong>Preparing application editor</strong>
              <span>Creating the durable draft for this request package.</span>
            </section>
          ) : null}
          {editorError ? <p className="intake-error">{editorError}</p> : null}
          {unmatchedEmail && unmatchedEmail.packageId === packageImport?.package_id && !editorLoading && !editorError && !duplicateDraft &&
            !activeCase?.selected_form_asset_id && !hasDraftEditsSinceDecision ? (
            <div>
              <p className="precheck-issue-warning" role="status">
                {missingRequestMessage(visibleAttachmentAssets, unmatchedEmail.unreadable)}
              </p>
              <button className="secondary-action ui-secondary-action" type="button"
                disabled={intakeInteractionLocked || preparingSource} onClick={() => wordInputRef.current?.click()}>
                Choose request form…
              </button>
              {!activeCase && unmatchedEmail.unreadable.length === 0 ? (
                <button className="secondary-action ui-secondary-action" type="button"
                  disabled={intakeInteractionLocked || preparingSource || importing}
                  onClick={() => void handleManualApplication()}>
                  Fill in application manually
                </button>
              ) : null}
            </div>
          ) : null}
          {packageImport && activeCase != null ? (
            <NewProjectApplicationEditor
              {...applicationEditorCompatibilityProps(displayedCompletionError)}
              activeCase={activeCase}
              autoSaveError={autoSaveError}
              disabled={
                editorLoading ||
                completionLoading ||
                specifiedLtrPreviewActive ||
                localDuplicateActive ||
                Boolean(activeCase.confirmed_project_id) ||
                Boolean(activeCase.base_editing_frozen)
              }
              fieldValues={fieldValues}
              importMessage={importedFormDisplayName}
              completionResult={completionResult}
              lookupError={lookupError}
              projectFields={projectFields}
              requestedTestingRows={requestedTestingRows}
              requiredState={requiredState}
              sampleRows={sampleRows}
              sourceFields={activeCase.fields}
              onFieldValuesChange={(values) => {
                setFieldValues(values);
                fieldValuesRef.current = values;
                setHasDraftEditsSinceDecision(true);
              }}
              onRequestedTestingRowsChange={(rows) => {
                setRequestedTestingRows(rows);
                requestedTestingRowsRef.current = rows;
                setHasDraftEditsSinceDecision(true);
              }}
              onSampleRowsChange={(rows) => {
                setSampleRows(rows);
                sampleRowsRef.current = rows;
                setHasDraftEditsSinceDecision(true);
              }}
            />
          ) : !packageImport ? (
            <section className="new-project-editor-panel new-project-editor-empty">
              <strong>Start a project request</strong>
              <button className="secondary-action ui-secondary-action" type="button"
                disabled={intakeInteractionLocked || preparingSource || importing}
                onClick={() => wordInputRef.current?.click()}>
                Choose request form…
              </button>
              <button className="secondary-action ui-secondary-action" type="button"
                disabled={intakeInteractionLocked || preparingSource || importing}
                onClick={() => void handleManualApplication()}>
                Fill in application manually
              </button>
            </section>
          ) : null}
        </main>
      </div>

      {materialsOpen && packageImport && <SaveMaterialsDialog packageId={packageImport.package_id} onClose={() => setMaterialsOpen(false)} />}

      {specifiedLtrWorkbookPreview ? (
        <SpecifiedLtrWorkbookAuthorityPreviewPanel
          confirming={completionLoading}
          preview={specifiedLtrWorkbookPreview}
          onCancel={clearSpecifiedLtrWorkbookPreview}
          onConfirm={() => void confirmSpecifiedLtrWorkbookPreview()}
        />
      ) : null}

      {localDuplicateConflict ? (
        <LocalLtrDuplicateConflictPanel
          confirming={duplicateConfirming}
          conflict={localDuplicateConflict}
          onCancel={handleLocalDuplicateCancel}
          onConfirm={(resolution) => confirmDuplicateResolution(resolution)}
          onOpenExisting={openExistingDuplicateProject}
        />
      ) : null}

      {packageImport && activeCase != null ? (
        <NewProjectCompletionDock
          completionDisabled={completionDisabled}
          completionError={completionError}
          completionLoading={completionLoading}
          requiredActions={requiredActions}
          disabled={
            completionLoading ||
            specifiedLtrPreviewActive ||
            editorLoading ||
            localDuplicateActive ||
            Boolean(activeCase.confirmed_project_id)
          }
          missingKeys={setupMissingKeys}
          values={setupValues}
          onChange={(values) => {
            if (values.projectLeader !== setupValuesRef.current.projectLeader) leaderTouched.current = true;
            setSetupValues(values);
            setupValuesRef.current = values;
            setHasDraftEditsSinceDecision(true);
            setCompletionSetupError(null);
          }}
          onComplete={() => void completeProject()}
          onSaveMaterials={() => setMaterialsOpen(true)}
        />
      ) : (
        <div className="step-footer new-project-completion-dock new-project-completion-dock-empty">
          <span />
          <button
            className="secondary-action"
            disabled={!packageImport || completionLoading || editorLoading || localDuplicateActive}
            title={!packageImport ? "Import an email or application form first." : "Save the imported email and attachments"}
            type="button"
            onClick={() => setMaterialsOpen(true)}
          >
            Save materials
          </button>
        </div>
      )}
    </section>
  );

  async function tryResolveDuplicateWithMemo(
    duplicate: DraftDuplicateCheck,
    packageId: string,
    asset: IntakeAsset | null,
    importMessageText: string | null,
    isCurrent = () => true
  ): Promise<boolean> {
    if (!lastDuplicateDecision || hasDraftEditsSinceDecision) {
      return false;
    }
    const assetId = asset?.asset_id ?? null;
    if (
      lastDuplicateDecision.caseId !== duplicate.existing_case_id
      || lastDuplicateDecision.assetId !== assetId
      || !duplicate.allowed_actions.includes(lastDuplicateDecision.action)
    ) {
      return false;
    }
    const resolution = {
      action: lastDuplicateDecision.action,
      caseId: duplicate.existing_case_id,
    };
    try {
      if (asset && importMessageText) {
        const selection = await selectIntakeApplicationForm(
          packageId,
          asset.asset_id,
          true,
          resolution
        );
        if (isCurrent()) await applySelectedDraft(selection, importMessageText, isCurrent);
      } else {
        const draft = await ensureNewProjectApplicationDraft(packageId, resolution);
        if (isCurrent()) await applyPreparedDraft(draft, isCurrent);
      }
      return true;
    } catch {
      return false;
    }
  }
}

function draftDuplicateConflictFromError(error: unknown): DraftDuplicateCheck | null {
  if (
    !(error instanceof ApiRequestError) ||
    error.status !== 409 ||
    !error.detail ||
    typeof error.detail !== "object" ||
    !("classification" in error.detail)
  ) {
    return null;
  }
  return error.detail as DraftDuplicateCheck;
}

function missingRequestMessage(attachments: IntakeAsset[], unreadable: string[]): string {
  const messages: string[] = [];
  if (unreadable.length) {
    messages.push(`Could not verify the request form in ${unreadable.join(", ")}. Open the file in Word or choose a readable E-3718 .docx request form.`);
  }
  const legacyFiles = attachments.filter(asset => asset.extension.toLowerCase() === ".doc");
  if (legacyFiles.length) {
    const names = legacyFiles.map(asset => asset.original_name).join(", ");
    messages.push(`Legacy Word files could not be checked (${names}). If one contains the request, save it as a .docx in Word and choose that copy.`);
  }
  return messages.join(" ") || "No E-3718 Laboratory Testing Request was found in the email attachments.";
}

function emptySetupValues(defaultProjectLeader = ""): NewProjectSetupConfirmationValues {
  return {
    ltrMode: "auto",
    specifiedLtrNumber: "",
    testItem: "",
    sampleDescription: "",
    testTypeInSheet: "",
    projectLeader: defaultProjectLeader,
    labPerformingTests: "Dongguan"
  };
}

function cloneRows<T extends Record<string, unknown>>(rows: T[]): T[] {
  return rows.map((row) => ({ ...row }));
}

function setupValuesFromProjectSetup(
  projectSetup: Record<string, unknown> | undefined,
  defaultProjectLeader = ""
): NewProjectSetupConfirmationValues {
  const rawLtrMode = stringValue(projectSetup?.ltr_mode);
  return {
    ltrMode: rawLtrMode === "specified" ? "specified" : "auto",
    specifiedLtrNumber: stringValue(projectSetup?.specified_ltr_number),
    testItem: stringValue(projectSetup?.test_item),
    sampleDescription: stringValue(projectSetup?.sample_description),
    testTypeInSheet: stringValue(projectSetup?.test_type_in_sheet),
    projectLeader: Object.prototype.hasOwnProperty.call(projectSetup ?? {}, 'project_leader')
      ? stringValue(projectSetup?.project_leader) : defaultProjectLeader,
    labPerformingTests: stringValue(projectSetup?.lab_performing_tests) || "Dongguan"
  };
}

function projectSetupPayload(
  values: NewProjectSetupConfirmationValues,
  preserveBlankLeader = false
): Record<string, string> {
  const payload: Record<string, string> = {
    ltr_mode: values.ltrMode
  };
  if (values.ltrMode === "specified") {
    assignText(payload, "specified_ltr_number", values.specifiedLtrNumber);
  }
  assignText(payload, "test_item", values.testItem);
  assignText(payload, "sample_description", values.sampleDescription);
  assignText(payload, "test_type_in_sheet", values.testTypeInSheet);
  assignText(payload, "project_leader", values.projectLeader);
  if (preserveBlankLeader && !values.projectLeader.trim()) payload.project_leader = '';
  assignText(payload, "lab_performing_tests", values.labPerformingTests);
  return payload;
}

function firstText(...values: Array<string | null | undefined>): string | null {
  for (const value of values) {
    if (typeof value !== "string") {
      continue;
    }
    const text = value.trim();
    if (text) {
      return text;
    }
  }
  return null;
}

function assignText(payload: Record<string, string>, key: string, value: string): void {
  const text = value.trim();
  if (text) {
    payload[key] = text;
  }
}

function applicationEditorCompatibilityProps(
  completionError: string | null
): { completionError: string | null } {
  return { completionError };
}

function stableSetupJson(values: Record<string, unknown>): string {
  const sorted = Object.fromEntries(
    Object.keys(values)
      .sort()
      .map((key) => [key, values[key]])
  );
  return JSON.stringify(sorted);
}

function stringValue(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function packageDetailToImport(detail: IntakePackageDetail, previous: IntakePackageImport | null): IntakePackageImport {
  const assets = [...detail.assets];
  if (previous?.package_id === detail.package_id) {
    // Reloads include updated roles but older stored packages don't record attachment order.
    const positions = new Map(previous.assets.map((asset, index) => [asset.asset_id, index]));
    assets.sort((left, right) =>
      (positions.get(left.asset_id) ?? positions.size) - (positions.get(right.asset_id) ?? positions.size)
    );
  }
  return {
    package_id: detail.package_id,
    source_type: detail.source_type,
    package_status: detail.package_status,
    source_original_name: detail.source_original_name,
    subject: detail.subject,
    sender_name: detail.sender_name,
    sender_email: detail.sender_email,
    received_at: detail.received_at,
    asset_count: detail.asset_count,
    candidate_count: detail.candidate_count,
    next_action: detail.next_action,
    assets
  };
}
