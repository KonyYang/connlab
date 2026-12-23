import { getRuntimeEnvironment } from "../../runtimeEnvironment";
import { useEffect, useRef, useState } from "react";
import {
  confirmProjectBasicInformation,
  getNewProjectCompletionOptions,
  getProject,
  getProjectBasicInformation,
  getProjectLifecycle,
  isProjectLifecycleReadonlyErrorDetail,
  listProjectLtrs,
  saveProjectBasicInformationDraft,
  type NewProjectCompletionOptions,
  type Project,
  type ProjectBasicInformationResponse,
  type ProjectBasicInformationTestRequirementRow,
  type ProjectLifecycleResponse,
} from "../../api/client";
import {
  deriveProjectLifecycleReadonlyView,
  deriveReadonlyApiErrorMessage,
  type ProjectLifecycleReadonlyView,
} from "../project-lifecycle/projectLifecycleReadonlyModel";
import { buildProjectIdentityLine } from "../projectIdentity";
import { getBasicInformationConfirmedBy } from "./currentUserDisplay";
import { normalizeBasicInformationFieldValues, sampleDepositionFromDisposition } from "./basicInformationFieldConfig";
import { requiresBasicInformationConfirmation } from "./basicInformationSelectors";

export type BackToWorkbenchOptions = {
  refreshBasicInformation: boolean;
};

export type ProjectBasicInformationInitialValuesMode = "draft" | "authoritative";

type BasicInformationEdit = {
  values: Record<string, string>;
  testRequirementRows?: ProjectBasicInformationTestRequirementRow[];
};

export type ProjectBasicInformationModel = BasicInformationEdit & {
  response: ProjectBasicInformationResponse | null;
  testTypeInSheetOptions: string[];
  identityLabel: string;
  loading: boolean;
  saving: boolean;
  confirming: boolean;
  confirmationRequired: boolean;
  error: string | null;
  savedMessage: string | null;
  lifecycleReadonlyView: ProjectLifecycleReadonlyView;
  updateValue: (key: string, value: string) => void;
  updateTestRequirementRows: (rows: ProjectBasicInformationTestRequirementRow[]) => void;
  confirm: () => Promise<void>;
  back: () => void;
  pending: boolean;
  returnTarget: string;
};

// Resume only this tab's retained draft, while both the authority and draft still match.
const retained = new Map<string, string>();
function snapshot(response: ProjectBasicInformationResponse) {
  return JSON.stringify([response.latest_confirmed, response.draft, response.changed_source_fields]);
}

export function useProjectBasicInformationModel({
  projectId,
  initialValuesMode = "authoritative",
  onDraftSaved,
  onBackToWorkbench,
}: {
  projectId: string;
  initialValuesMode?: ProjectBasicInformationInitialValuesMode;
  onDraftSaved?: () => void;
  onBackToWorkbench: (options: BackToWorkbenchOptions) => void;
}): ProjectBasicInformationModel {
  const runtime = getRuntimeEnvironment();
  const key = JSON.stringify([runtime?.environment, runtime?.instance_id, projectId]);
  const edited = useRef(false);
  const [response, setResponse] = useState<ProjectBasicInformationResponse | null>(null);
  const [{values, testRequirementRows}, setEditable] = useState<BasicInformationEdit>({values: {}});
  const [completionOptions, setCompletionOptions] =
    useState<NewProjectCompletionOptions | null>(null);
  const [lifecycle, setLifecycle] = useState<ProjectLifecycleResponse | null>(null);
  const [project, setProject] = useState<Project | null>(null);
  const [latestLtr, setLatestLtr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedMessage, setSavedMessage] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [draftDirty, setDraftDirty] = useState(false);
  const autosaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const autosaveRevisionRef = useRef(0);
  const draftSavedCallbackRef = useRef(onDraftSaved);
  draftSavedCallbackRef.current = onDraftSaved;

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setSaving(false);
    setDraftDirty(false);
    setSavedMessage(null);
    setError(null);
    void Promise.all([
      getProjectBasicInformation(projectId),
      getProjectLifecycle(projectId),
      getNewProjectCompletionOptions(),
    ])
      .then(([nextResponse, nextLifecycle, nextCompletionOptions]) => {
        if (cancelled) {
          return;
        }
        setResponse(nextResponse);
        setLifecycle(nextLifecycle);
        setCompletionOptions(nextCompletionOptions);
        const resume = retained.get(key) === snapshot(nextResponse) && !nextLifecycle.readonly;
        if (!resume) retained.delete(key);
        edited.current = false;
        const authoritative = initialValuesMode === "authoritative" && !resume && nextResponse.latest_confirmed;
        setEditable({
          values: normalizeBasicInformationFieldValues(authoritative ? selectAuthoritativeValues(nextResponse) : nextResponse.draft.values),
          testRequirementRows: (authoritative ? authoritative.test_requirement_rows : nextResponse.draft.test_requirement_rows) ?? undefined,
        });
        setDraftDirty(false);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load Basic Information.");
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [initialValuesMode, projectId, key]);

  useEffect(() => {
    let cancelled = false;
    void Promise.allSettled([getProject(projectId), listProjectLtrs(projectId)]).then(
      ([projectResult, ltrResult]) => {
        if (cancelled) {
          return;
        }
        if (projectResult.status === "fulfilled") {
          setProject(projectResult.value);
        }
        if (ltrResult.status === "fulfilled") {
          const ltrs = ltrResult.value;
          setLatestLtr(ltrs.length > 0 ? ltrs[ltrs.length - 1].ltr_number : null);
        }
      }
    );
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  useEffect(() => {
    if (lifecycle?.readonly) {
      return;
    }
    if (!draftDirty) {
      return;
    }
    let active = true;
    if (autosaveTimerRef.current) {
      clearTimeout(autosaveTimerRef.current);
    }
    autosaveTimerRef.current = setTimeout(() => {
      const revision = autosaveRevisionRef.current;
      const draftValues = { ...values };
      setSaving(true);
      setError(null);
      const save = testRequirementRows === undefined
        ? saveProjectBasicInformationDraft(projectId, draftValues)
        : saveProjectBasicInformationDraft(projectId, draftValues, testRequirementRows);
      void save.then((nextResponse) => {
          if (!active || autosaveRevisionRef.current !== revision) {
            return;
          }
          setResponse(nextResponse);
          setSavedMessage("Draft saved automatically.");
          setDraftDirty(false);
          setSaving(false);
          draftSavedCallbackRef.current?.();
        })
        .catch((err) => {
          if (active && autosaveRevisionRef.current === revision) {
            setError(readonlyAwareErrorMessage(err, "Failed to save Basic Information draft."));
            setSaving(false);
          }
        });
    }, 500);
    return () => {
      active = false;
      if (autosaveTimerRef.current) {
        clearTimeout(autosaveTimerRef.current);
      }
    };
  }, [draftDirty, lifecycle, projectId, values, testRequirementRows, retry]);

  function updateEdit(change: (previous: BasicInformationEdit) => BasicInformationEdit): void {
    if (lifecycle?.readonly) return;
    setSavedMessage(null);
    setError(null);
    autosaveRevisionRef.current += 1;
    setEditable(change);
    edited.current = true;
    setDraftDirty(true);
  }

  function updateValue(key: string, value: string): void {
    updateEdit((previous) => {
      const nextValues = { ...previous.values, [key]: value };
      if (key === "post_testing_disposition") {
        const previousDisposition = previous.values.post_testing_disposition?.trim() ?? "";
        const previousSampleDeposition = previous.values.sample_deposition?.trim() ?? "";
        if (
          !previousSampleDeposition ||
          previousSampleDeposition === previousDisposition ||
          previousSampleDeposition === sampleDepositionFromDisposition(previousDisposition)
        ) {
          nextValues.sample_deposition = sampleDepositionFromDisposition(value);
        }
      }
      return {...previous, values: nextValues};
    });
  }

  function updateTestRequirementRows(rows: ProjectBasicInformationTestRequirementRow[]): void {
    updateEdit((previous) => ({
      values: {
        ...previous.values,
        tests_to_be_performed: rows.map(row => row.tests_to_be_performed.trim()).filter(Boolean).join("\n"),
        applicable_specifications: rows.map(row => row.applicable_specifications.trim()).filter(Boolean).join("\n"),
      },
      testRequirementRows: rows,
    }));
  }

  async function confirm(): Promise<void> {
    if (lifecycle?.readonly) {
      setError(deriveProjectLifecycleReadonlyView(lifecycle).message);
      return;
    }
    if (confirming || saving || !requiresBasicInformationConfirmation(response, values, testRequirementRows)) {
      return;
    }
    if (autosaveTimerRef.current) {
      clearTimeout(autosaveTimerRef.current);
    }
    setConfirming(true);
    setError(null);
    try {
      const nextValues = normalizeBasicInformationFieldValues(values);
      const confirmedBy = getBasicInformationConfirmedBy();
      const nextResponse = await (testRequirementRows === undefined
        ? confirmProjectBasicInformation(projectId, nextValues, confirmedBy)
        : confirmProjectBasicInformation(projectId, nextValues, confirmedBy, testRequirementRows));
      setResponse(nextResponse);
      setEditable({
        values: normalizeBasicInformationFieldValues(nextResponse.draft.values),
        testRequirementRows: nextResponse.draft.test_requirement_rows ?? undefined,
      });
      retained.delete(key);
      onBackToWorkbench({ refreshBasicInformation: true });
    } catch (err) {
      setError(readonlyAwareErrorMessage(err, "Failed to confirm Basic Information."));
    } finally {
      setConfirming(false);
    }
  }

  function back(): void {
    if (draftDirty) {
      setError(null);
      setRetry(n => n + 1);
      return;
    }
    if (response && (edited.current || initialValuesMode === "draft")) retained.set(key, snapshot(response));
    onBackToWorkbench({ refreshBasicInformation: false });
  }

  return {
    response,
    values,
    testTypeInSheetOptions: completionOptions?.test_type_in_sheet_options ?? [],
    identityLabel: buildBasicInformationIdentityLabel({
      latestLtr,
      project,
      values,
      projectId,
    }),
    loading,
    saving,
    confirming,
    confirmationRequired: requiresBasicInformationConfirmation(response, values, testRequirementRows),
    error,
    savedMessage,
    lifecycleReadonlyView: deriveProjectLifecycleReadonlyView(lifecycle),
    updateValue,
    testRequirementRows,
    updateTestRequirementRows,
    confirm,
    back,
    pending: saving || (draftDirty && !error),
    returnTarget: window.history.state?.reportOrigin === projectId ? "Report" : "Workbench",
  };
}

function selectAuthoritativeValues(
  response: ProjectBasicInformationResponse
): Record<string, string> {
  if (!response.latest_confirmed) {
    return response.draft.values;
  }
  const values = { ...response.latest_confirmed.values };
  const suggestions = response.field_suggestions;
  if (!response.latest_confirmed.test_requirement_rows && !values.applicable_specifications?.trim() && suggestions.applicable_specifications) {
    values.applicable_specifications = suggestions.applicable_specifications.source_value;
  }
  if (!values.results_format?.trim() && suggestions.results_format) {
    values.results_format = suggestions.results_format.source_value;
  }
  if (values.send_copies_recipients === undefined && suggestions.send_copies_recipients) {
    values.send_copies_recipients = suggestions.send_copies_recipients.source_value;
  }
  return values;
}

function readonlyAwareErrorMessage(err: unknown, fallback: string): string {
  const detail =
    err && typeof err === "object" && "detail" in err
      ? (err as { detail: unknown }).detail
      : null;
  if (
    isProjectLifecycleReadonlyErrorDetail(detail)
  ) {
    return deriveReadonlyApiErrorMessage(detail);
  }
  return err instanceof Error ? err.message : fallback;
}

function buildBasicInformationIdentityLabel({
  latestLtr,
  project,
  values,
  projectId,
}: {
  latestLtr: string | null;
  project: Project | null;
  values: Record<string, string>;
  projectId: string;
}): string {
  return buildProjectIdentityLine({
    project,
    latestLtr,
    projectId,
    productFallback: values.product_description,
    testItemFallback: values.test_item || values.tests_to_be_performed,
  });
}
