import {createContext, useCallback, useContext, useEffect, useRef, useState} from "react";
import {
  ApiRequestError, fetchConfirmedMatrixTestRecordPreview, getGroupCompletion, getProjectLifecycle,
  type GroupCompletion, type ConfirmedMatrixTestRecordPreview, type ProjectLifecycleResponse,
} from "../../api/client";
import {listenTested} from "../../api/tested";
import {watchResultChanges} from "../../api/reportEvidenceChanges";
import {returnPosition} from "./worksheetNavigation";

async function readCompletion(projectId:string, signal?:AbortSignal) {
  try { return {ok:true as const, value:await getGroupCompletion(projectId,signal)}; }
  catch (error) { return {ok:false as const, error}; }
}

type Visit = {projectId:string; matrix?:string; completion?:ReturnType<typeof readCompletion>};
export const OverviewVisit = createContext<Visit | null>(null);

// A visit can read the current status in parallel with the active preview.
// Never share responses between visits, projects or Matrix revisions.
export function useOverviewReturn(projectId:string) {
  const visit = useRef<Visit | null>(null);
  useEffect(() => {
    const origin = returnPosition(projectId);
    if (visit.current?.projectId !== projectId) {
      visit.current = {projectId, matrix:origin?.step?.matrix ?? origin?.matrix, completion:readCompletion(projectId)};
    }
  },[projectId]);
  return visit;
}

export type OverviewSource = {
  projectId: string;
  preview?: ConfirmedMatrixTestRecordPreview;
  lifecycle?: ProjectLifecycleResponse | null;
};

export function useOverviewReads({projectId,preview:provided,lifecycle}:OverviewSource) {
  const visit = useContext(OverviewVisit);
  const [loaded, setLoaded] = useState<ConfirmedMatrixTestRecordPreview>();
  const [access, setAccess] = useState<ProjectLifecycleResponse>();
  const [failure, setFailure] = useState<"not_ready" | "error">();
  const [loadingGroups,setLoadingGroups] = useState(true);
  const [completion, setCompletion] = useState<GroupCompletion | null>(null);
  const [completionError,setCompletionError] = useState<string | null>(null);
  const preview = provided ?? loaded;
  const matrixId = preview?.confirmed_matrix_id;
  const generation = useRef(0);
  const activeMatrix = useRef(matrixId);
  activeMatrix.current = matrixId;
  const revision = useRef(-1);
  const management = useRef(-1);
  const refreshGroups = useRef<() => void>(() => {});
  const acceptSave = useCallback((snapshot:GroupCompletion, started:number) => {
    if (started !== generation.current || snapshot.revision < revision.current ||
        (snapshot.management_revision ?? 0) < management.current) {
      refreshGroups.current();
      return;
    }
    // A read started before the PUT may still be in flight.
    generation.current++;
    revision.current = snapshot.revision;
    management.current = snapshot.management_revision ?? 0;
    setCompletion(snapshot);
    setLoadingGroups(false);
    setCompletionError(null);
  },[]);

  // The routed Workbench supplies both reads. Standalone projections can still
  // resolve them independently. An explicit null means access is unverified.
  useEffect(() => {
    if (provided) return;
    let active = true;
    void fetchConfirmedMatrixTestRecordPreview(projectId).then(value => {
      if (active) setLoaded(value);
    }, error => {
      if (active) setFailure(error instanceof ApiRequestError && error.status === 404 ? "not_ready" : "error");
    });
    return () => { active = false; };
  },[provided,projectId]);
  useEffect(() => {
    if (lifecycle !== undefined) return;
    let active = true;
    void getProjectLifecycle(projectId).then(value => { if (active) setAccess(value); },
      () => { if (active) setAccess(undefined); });
    return () => { active = false; };
  },[projectId,lifecycle]);

  useEffect(() => {
    let current:AbortController | undefined;
    revision.current = -1;
    management.current = -1;
    const refresh = (request?:Visit["completion"]) => {
      current?.abort();
      setLoadingGroups(true);
      setCompletionError(null);
      const {signal} = current = new AbortController();
      const id = ++generation.current;
      void (request ?? readCompletion(projectId,signal)).then(result => {
        if (signal.aborted || generation.current !== id) return;
        const value = result.ok ? result.value : null;
        if (request && (!value || value.confirmed_matrix_id !== activeMatrix.current)) {
          refresh();
          return;
        }
        setLoadingGroups(false);
        if (value && value.confirmed_matrix_id !== activeMatrix.current && activeMatrix.current) {
          setCompletion(null);
          setCompletionError("Matrix changed. Refresh the project to update Test Status.");
          return;
        }
        if (!value || value.project_id !== projectId || !Number.isSafeInteger(value.revision) || value.revision < revision.current ||
            (value.management_revision ?? 0) < management.current) {
          setCompletion(null);
          if (result.ok || !(result.error instanceof ApiRequestError && result.error.status === 404)) {
            setCompletionError("Test Status unavailable. Refresh the project to check progress.");
          }
          return;
        }
        revision.current = value.revision;
        management.current = value.management_revision ?? 0;
        setCompletion(value);
        setCompletionError(null);
      });
    };
    const update = () => refresh();
    refreshGroups.current = update;
    const initial=visit?.projectId===projectId && (!visit.matrix || visit.matrix===provided?.confirmed_matrix_id)
      ? visit.completion : undefined;
    if (visit) visit.completion=undefined;
    refresh(initial);
    const stopTested = listenTested(data => {
      if (data?.project_id !== projectId || data.matrix_id !== activeMatrix.current ||
          !Number.isSafeInteger(data.revision) ||
          (data.revision <= revision.current && (data.management_revision ?? 0) <= management.current)) return;
      revision.current = Math.max(data.revision,revision.current);
      management.current = Math.max(data.management_revision ?? 0,management.current);
      update();
    });
    const stopResults = watchResultChanges(projectId,update,true);
    window.addEventListener("focus",update);
    return () => {
      current?.abort();
      stopTested();
      stopResults?.();
      window.removeEventListener("focus",update);
    };
  },[projectId,provided?.confirmed_matrix_id,visit]);

  const authority = lifecycle === undefined ? access : lifecycle;
  const canEdit = !completion?.read_only && !!authority && (!authority.project_id || authority.project_id === projectId)
    && authority.readonly === false && (!authority.registry_state || authority.registry_state === "active");
  const verified = preview?.project_id === projectId && matrixId ? preview : null;
  const changed = completion && completion.confirmed_matrix_id !== matrixId;
  return {preview:verified, state:verified?.preview_status ?? (preview ? "error" : failure ?? "loading"),
    completion:changed ? null : completion, generation, acceptSave, refreshGroups, loadingGroups, canEdit,
    completionError:changed && verified ? "Matrix changed. Refresh the project to update group completion." : completionError};
}
