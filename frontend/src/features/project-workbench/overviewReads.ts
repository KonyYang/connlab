import {createContext, useContext, useEffect, useRef, useState} from "react";
import {
  ApiRequestError, fetchConfirmedMatrixTestRecordPreview, getGroupCompletion, getProjectLifecycle,
  type GroupCompletion, type ConfirmedMatrixTestRecordPreview, type ProjectLifecycleResponse,
} from "../../api/client";
import {getWorksheetDrafts, type WorksheetDrafts} from "../../api/resultsWorksheet";
import {watchResultChanges} from "../../api/reportEvidenceChanges";
import {returnPosition} from "./worksheetNavigation";

async function readCompletion(projectId:string) {
  try { return {ok:true as const, value:await getGroupCompletion(projectId)}; }
  catch (error) { return {ok:false as const, error}; }
}

type Visit = {projectId:string; matrix:string; completion:ReturnType<typeof readCompletion>};
export const OverviewVisit = createContext<Visit | null>(null);

// A return visit can read descriptions in parallel with the active preview.
// Never share responses between visits, projects or Matrix revisions.
export function useOverviewReturn(projectId:string) {
  const visit = useRef<Visit | null>(null);
  useEffect(() => {
    const origin = returnPosition(projectId);
    if (origin && visit.current?.projectId !== projectId) {
      visit.current = {projectId, matrix:origin.step.matrix, completion:readCompletion(projectId)};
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
  const [drafts,setDrafts] = useState<WorksheetDrafts | null>(null);
  const [unavailable,setUnavailable] = useState(false);
  const preview = provided ?? loaded;
  const matrixId = preview?.confirmed_matrix_id;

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
    let active = true;
    const request = visit?.projectId === projectId && visit.matrix === provided?.confirmed_matrix_id
      ? visit.completion : readCompletion(projectId);
    void request.then(result => {
      if (!active) return;
      if (result.ok) setCompletion(result.value);
      else if (!(result.error instanceof ApiRequestError && result.error.status === 404)) {
        setCompletionError("Group completion is unavailable.");
      }
      setLoadingGroups(false);
    });
    return () => { active = false; };
  },[projectId,provided?.confirmed_matrix_id,visit]);

  useEffect(() => {
    if (!matrixId || preview?.project_id !== projectId || preview.preview_status !== "ready") return;
    let current:AbortController | undefined;
    const refresh=()=>{
      current?.abort();
      const {signal}=current=new AbortController();
      setDrafts(null);
      setUnavailable(false);
      void getWorksheetDrafts(projectId,matrixId,signal,true).then(data => {
        if (signal.aborted) return;
        if (data.project_id === projectId && data.matrix_id === matrixId) setDrafts(data);
        else setUnavailable(true);
      }).catch(() => { if (!signal.aborted) setUnavailable(true); });
    };
    const unsubscribe=watchResultChanges(projectId,refresh);
    refresh();
    return ()=>{current?.abort();unsubscribe?.();};
  },[projectId,matrixId,preview?.project_id,preview?.preview_status]);

  const authority = lifecycle === undefined ? access : lifecycle;
  const canEdit = !!authority && (!authority.project_id || authority.project_id === projectId)
    && authority.readonly === false && (!authority.registry_state || authority.registry_state === "active");
  const verified = preview?.project_id === projectId && matrixId ? preview : null;
  const changed = completion && completion.confirmed_matrix_id !== matrixId;
  return {preview:verified, state:verified?.preview_status ?? (preview ? "error" : failure ?? "loading"),
    completion:changed ? null : completion, setCompletion, loadingGroups, canEdit,
    completionError:changed && verified ? "Matrix changed. Refresh the project to update group completion." : completionError,
    setCompletionError, drafts:drafts?.project_id===projectId && drafts.matrix_id===matrixId ? drafts : null, unavailable};
}
