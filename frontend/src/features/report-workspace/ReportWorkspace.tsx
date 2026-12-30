import {LocalEdits} from './LocalEdits';
import {useReportVisit,type ReportActivity} from './ReportVisit';
import {VerifiedReadContext} from './verifiedRead';
import {DraftListener,InternalReportMode,ReadingPeerChapter} from './reportContentMode';
import {WorksheetImportHost} from './WorksheetImportHost';
import {reportAccess} from './reportAccess';
import {ReportHeader} from "./ReportLayout";
import { ActionBar, ActionButton } from "../../components/common/Actions";
import {downloadBlob} from './downloadBlob';
import {clearPending} from './pendingChapter';
import {runtimeSessionStorage} from '../../runtimeEnvironment';
import {useReportLeaveGuard} from './useReportLeaveGuard';
import {DeliveryRecovery} from './DeliveryRecovery';
import {useCallback,useEffect,useLayoutEffect,useRef,useState,type ReactElement} from "react";
import {
  ApiRequestError, cancelLlcrResultPreview, confirmLlcrResultImport, fetchReportWorkspace,
  inspectLlcrResultWorkbook, type EquipmentListOneClickResult,
  type LlcrImportPreview, type ReportWorkspaceState,
} from "../../api/client";
import {ErrorMessage} from "../../components/common/ErrorMessage";
import {LlcrImportPreviewDialog} from "./LlcrImportPreviewDialog";
import {LlcrSection} from "./LlcrSection";
import {DeliveryHistory} from "./DeliveryScope";
import {StepForceImport} from "./StepForceImport";
import {ElectricalWorkbookImport} from "./ElectricalWorkbookImport";
import type {ChapterHandle} from "./WordChapterEditor";
import {ReportContentEditor} from "./ReportContentEditor";
import {ReportPreview} from "./ReportPreview";
import {PreviewContext,type PreviewInputs} from "./previewInputs";
import {ReportDialog} from "./ReportDialog";
import {ReportImport} from "./ReportImport";
import {ProjectDetails,ReportStart,ReportTemplateInformation} from "./ReportStart";
import {ReportChangeDialog,ReportInformationError} from "./ReportPreparation";
import {retainWordSource,useReportPreparation} from "./useReportPreparation";
import type {StepLink} from './stepLink';
import {ReportResultsChapter} from './ReportResultsChapter';
import {adoptCurrentReportWorkingCopy, liveReportAction, syncLiveReport, updateWorkingCopyLlcr, updateWorkingCopyEquipment, selectReportBase,
  previewTableFormat, applyTableFormat,
  downloadReportArtifact, downloadReportDraft, openReportOutput, type LiveAction, type ReportAuthoringState} from "../../api/reportAuthoring";
import {useLiveReport} from "./useLiveReport";
import {ReportHistory} from "./ReportHistory";
import {InternalReportDialog,type InternalAction,type InternalDialog} from './InternalReportDialog';
import {ReportTableFormat, type TableFormatReview} from "./ReportTableFormat";
import {
  buildLlcrConfirmationDecisions, buildEquipmentSelectionInput, createLlcrDecisionDrafts,
  officialCustomerForHeaderReview, deriveReportWorkspaceReadiness, type LlcrDecisionDrafts, type LlcrOutcome,
} from "./reportWorkspaceModel";

type ReportWorkspaceProps = {
  initialChapter?:number;
  evidenceStep?: StepLink | null;
  projectId: string;
  onBack: () => void;
  onOpenBasicInformation?: () => void;
  returnToHeader?: boolean;
  onHeaderReturned?: () => void;
  identityLabel?: string;
};

type BusyAction = "inspect"|"confirm"|"cancel"|"llcr"|"equipment-update"|"download"|"open-word"|"authoring"|null;

export function ReportWorkspace(props:ReportWorkspaceProps) {
  return <ProjectReport key={props.projectId} {...props} />;
}

function ProjectReport({initialChapter,projectId,onBack,onOpenBasicInformation,returnToHeader,onHeaderReturned,identityLabel="Connector Project",evidenceStep}:ReportWorkspaceProps):ReactElement {
  const [state,setState] = useState<ReportWorkspaceState|null>(null);
  const [finderError,setFinderError] = useState(false);
  const visit=useReportVisit();
  const viewActive=visit?.active ?? true;
  const [activity,setActivity]=useState<ReportActivity>({});
  const unresolved=!!activity.pending || !!activity.saving;
  const [activeDirty,setDirty] = useState(false);
  const [held,setHeld] = useState(false);
  const parked = useRef<{token:string;purposeKey:string}|undefined>(undefined);
  const onHeldPurpose = useCallback((draft?:{token:string;purposeKey:string})=>{
    parked.current=draft;
    setHeld(!!draft);
  },[]);
  const dirty = activeDirty || held;
  const [retained,setRetained] = useState(false);
  const [equipmentEdited,setEquipmentEdited] = useState(false);
  const equipmentDraftRaw = useRef<string|null|undefined>(undefined);
  const onDraftChanged=useCallback((value:boolean,kept=false,raw?:string|null)=>{
    equipmentDraftRaw.current=raw;
    setDirty(value);setRetained(kept);setEquipmentEdited(value && raw!==undefined);
  },[]);
  const [stepToolPending,setStepToolPending]=useState(false);
  const [toolEdited,setToolEdited] = useState(false);
  const [worksheetPending,setWorksheetPending] = useState(false);
  const [showWorksheet,setShowWorksheet] = useState(initialChapter === 6);
  const [handledLink,setHandledLink] = useState("");
  const [headerReturn,setHeaderReturn] = useState(returnToHeader);
  useEffect(()=>{ if (!evidenceStep) setHandledLink(""); },[evidenceStep]);
  const [importing,setImporting]=useState<{trigger:HTMLElement|null}>();
  function closeImport() {setImporting(undefined);setError(null);}
  function openImport(button:HTMLButtonElement) {
    setError(null);
    setImporting({trigger:button.closest('.report-file-options')?.querySelector('summary') ?? null});
  }
  const [history,setHistory] = useState(false);
  const [internalDialog,setInternalDialog]=useState<InternalDialog>();
  const reviewOutputStep=useRef<((step:StepLink)=>boolean)|null>(null);
  function showInternal(action:InternalAction,trigger:HTMLElement,content?:InternalDialog['content']){
    setError(null);setMessage(null);
    setInternalDialog({action,trigger,content});
  }
  const [formatting,setFormatting] = useState<TableFormatReview>();
  const [collision,setCollision]=useState<{trigger:HTMLButtonElement;revision:number;outputId:string;name:string;hash:string;review?:string;externalChange?:boolean}>();
  const [historyError,setHistoryError] = useState('');
  const [pollPaused,setPollPaused] = useState(false);
  const [revisionEditing,setRevisionEditing] = useState(false);
  const [previewing,setPreviewing] = useState(false);
  const [previewInputs]=useState<PreviewInputs>(()=>({onActiveChange:setPreviewing}));
  const [loadingError,setLoadingError] = useState('');
  const wordPicker = useRef<HTMLInputElement>(null);
  const mounted = useRef(true);
  const activeProject = useRef(projectId);
  const [pageBusyAction,setPageBusyAction] = useState<BusyAction>(null);
  const pageActionRef = useRef<BusyAction>(null);
  function setBusyAction(action:BusyAction) {pageActionRef.current=action;setPageBusyAction(action);}
  const authoringOperation = useRef<object | null>(null);
  const [authoringBusy, setAuthoringBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [preview, setPreview] = useState<LlcrImportPreview | null>(null);
  const [decisionDrafts, setDecisionDrafts] = useState<LlcrDecisionDrafts>({});
  const [equipmentSourceOpen, setEquipmentSourceOpen] = useState(false);
  const [equipmentFile, setEquipmentFile] = useState<File | null>(null);
  const [equipmentIds, setEquipmentIds] = useState("");
  const [equipmentResult, setEquipmentResult] = useState<Extract<EquipmentListOneClickResult, { status: "completed" }> | null>(null);
  const [equipmentStatus, setEquipmentStatus] = useState<string | null>(null);
  const equipmentRequest = useRef(false);
  const equipmentSequence = useRef(0);
  const equipmentTrigger = useRef<HTMLButtonElement>(null);

  const modal = !!(internalDialog || equipmentSourceOpen || equipmentResult || preview || history || formatting || importing || pollPaused || collision);
  const busyAction = pageBusyAction ?? (authoringBusy ? "authoring" : null);
  const unsaved = dirty || !!preview || stepToolPending || toolEdited || revisionEditing || worksheetPending || !!activity.dirty || unresolved;
  const saveRef=useRef<ChapterHandle>(null);
  const discardInputs=useRef<(()=>void)|undefined>(undefined);
  const discardPending=useCallback(()=>{
    discardInputs.current?.();
    saveRef.current?.discardPending();
    if (parked.current) {
      clearPending(projectId,parked.current.token);
      runtimeSessionStorage.removeItem(parked.current.purposeKey);
      onHeldPurpose();
    }
  },[projectId,onHeldPurpose]);
  // A result save owns its own version. Avoid replacing the working output
  // during input or a failed save, without creating a Word chapter edit.
  const session = useLiveReport(projectId,Boolean(busyAction) || modal || revisionEditing || worksheetPending || previewing || unresolved,unsaved,discardPending,activity.review,
    previewInputs,viewActive && !dirty && !stepToolPending && !toolEdited && !revisionEditing &&
      !activity.readFailed && !modal && !busyAction && !previewing && !unresolved);
  const authoringState = session.state;
  const live = authoringState?.live;
  const internal=!!live?.internal;
  const generating=internalDialog?.action==='generate';
  // Once this version has been captured, file generation cannot replace
  // the worksheet. Edits made while waiting belong to the next output.
  const outputOnly=generating && !!internalDialog.content && !!live?.structured_content &&
    !pageBusyAction && !collision && !session.loading;
  const migrating=!!live?.migration_required;
  const retainIssued=migrating && !!live?.issued && !!live.has_retained;
  const recovering=migrating || !!authoringState?.workingRecovery;
  const access = reportAccess(live);
  const blocked = !!session.notice || !live || access.locked || ['blocked','changed','folder'].includes(live.status);
  const preparing = live?.status==='preparing';
  const workingCopy = !recovering && (preparing || live?.status === 'current') ? authoringState?.outputs.at(-1) : undefined;
  const navigationBusy = !!busyAction || session.loading || !!collision;
  const locked = blocked || !!busyAction || session.loading || worksheetPending || unresolved || !!activity.readFailed;
  const readiness = state && deriveReportWorkspaceReadiness(state);
  const latestDataset = state?.datasets.at(-1) ?? null;
  const acceptAuthoringState = useCallback((next:ReportAuthoringState) => {
    session.accept(next);
    setToolEdited(false);
  },[session.accept]);

  function beginAuthoringOperation() {
    return locked ? null : acquireOperation();
  }
  function acquireOperation() {
    if (!mounted.current || pageActionRef.current || authoringOperation.current) return null;
    const token = {};
    authoringOperation.current = token;
    setAuthoringBusy(true);
    return () => {
      if (authoringOperation.current !== token) return;
      authoringOperation.current = null;
      if (mounted.current) setAuthoringBusy(false);
    };
  }

  const interruptedSave = !!authoringState?.delivery && authoringState.delivery.status !== 'completed';
  // Grant narrow operations to Chapter 8 or interrupted save only, never unlock the editor.
  const protectedOperation = access.locked && !session.notice && !navigationBusy && !worksheetPending
    && !dirty && !toolEdited && (interruptedSave ? !live?.issued : access.successorOnly)
    ? acquireOperation : undefined;
  const preparationLocked = dirty || locked || interruptedSave;
  const templateImportLocked = held || locked || interruptedSave || revisionEditing || toolEdited || (dirty && !(equipmentEdited && retained));
  const preparation = useReportPreparation(projectId,authoringState,preparationLocked,beginAuthoringOperation,acceptAuthoringState,setError,closeImport,templateImportLocked);
  const reviewing = !!preparation.review;
  useEffect(() => setPollPaused(reviewing),[reviewing]);
  const compareProject = (chapter?:number) => {
    if (workingCopy) void preparation.preview({mode:'update',output_id:workingCopy.output_id},chapter);
  };
  const publish=visit?.publish;
  const problem=session.notice?.message || activity.problem;
  const holdTarget=worksheetPending || toolEdited || revisionEditing || finderError || !!busyAction || modal ||
    !!activity.pending || !!activity.saving || !!problem;
  useLayoutEffect(()=>{
    publish?.({...activity,quiet:internal,problem,dirty:unsaved,holdTarget});
  },[publish,activity,problem,unsaved,holdTarget,internal]);
  const leave = useReportLeaveGuard(unresolved || !!preview || stepToolPending || worksheetPending || finderError || revisionEditing || toolEdited ||
    (activeDirty && !retained),visit?projectId:undefined,unresolved);
  useEffect(() => {
    mounted.current=true;
    return () => {mounted.current=false;equipmentSequence.current++;};
  },[]);
  useEffect(() => {setToolEdited(false);setStepToolPending(false);onDraftChanged(false);},[session.reset]);

  const refresh = useCallback(async () => {
    try {
      const next = await fetchReportWorkspace(projectId);
      if (mounted.current) {setState(next);setLoadingError('');}
    } catch (cause) {
      if (mounted.current) setLoadingError(errorMessage(cause,'Unable to load measurement data.'));
    }
  },[projectId]);
  useEffect(() => {void refresh();},[refresh]);


  async function fileAction(action:LiveAction,outputId?:string) {
    if (!authoringState || busyAction || worksheetPending || pageActionRef.current) return;
    setHistoryError('');setError(null);setMessage(null);setBusyAction('authoring');
    try {
      const next = await liveReportAction(projectId,action,authoringState.revision,outputId);
      if (!mounted.current) return;
      if (action!=='preview' && action!=='folder') acceptAuthoringState(next);
      if (action==='restore') setHistory(false);
      if (action==='backup') setHistory(true);
    } catch(cause) {
      (history ? setHistoryError : setError)(errorMessage(cause,'Unable to complete this report action. Check the file and retry.'));
    } finally {if(mounted.current)setBusyAction(null);}
  }

  function offerCreationReplacement(current:ReportAuthoringState,trigger:HTMLButtonElement) {
    const target=current.live;
    const outputId=current.outputs.at(-1)?.output_id;
    if (!outputId || target?.status!=='preparing' || reportAccess(target).locked || !target.can_create || !target.creation_replace_sha256) return false;
    setError(null);
    setCollision({trigger,revision:current.revision,outputId,name:target.file_name,
      hash:target.creation_replace_sha256,review:target.creation_review,externalChange:target.replacement_changed});
    return true;
  }

  function prepareAction(current:ReportAuthoringState,trigger:HTMLButtonElement) {
    const output=current.outputs.at(-1);
    if (!output || current.live?.status!=='preparing') return;
    if (offerCreationReplacement(current,trigger)) return;
    if (current.live.replacement_pending || current.live.creation_replace_sha256 || current.live.can_create===false) {
      // The live notice explains why the freshly saved draft cannot be written to Word.
      return;
    }
    void runAction('authoring',async()=>{
      const review=current.live?.creation_review;
      if (review && !window.confirm('Project details or the template changed. Create with the content shown here? Cancel to compare and update first.')) return null;
      try {
        const worksheetReview=current.live?.worksheet_review;
        const next=worksheetReview ? await liveReportAction(projectId,'create',current.revision,undefined,review,undefined,worksheetReview)
          : review ? await liveReportAction(projectId,'create',current.revision,undefined,review)
                          : await liveReportAction(projectId,'create',current.revision);
        if (mounted.current) acceptAuthoringState(next);
      } catch (cause) {
        if (!mounted.current || !(cause instanceof ApiRequestError) || cause.status!==409) throw cause;
        // A same-name report can appear after the last poll. Re-read the target
        // and offer the decision without resubmitting the write.
        const refreshed=await syncLiveReport(projectId);
        if (!mounted.current || refreshed.revision!==current.revision ||
            !offerCreationReplacement(refreshed,trigger)) throw cause;
        acceptAuthoringState(refreshed);
      }
      return null;
    });
  }

  async function openWordFile(file:File) {
    if (!authoringState || locked) return;
    if (workingCopy && !window.confirm('Replace '+live?.file_name+' with '+file.name+'? The previous version will remain in Version history.')) return;
    const source = await retainWordSource(projectId,file,'original',authoringState.revision,() => mounted.current,acceptAuthoringState);
    if (!source || !mounted.current) return;
    const next = await selectReportBase(projectId,source.source_id,source.revision,workingCopy ? true : undefined);
    if (mounted.current) acceptAuthoringState(next);
  }

  async function runAction(
    action: Exclude<BusyAction,null>,
    operation: () => Promise<string | null>
  ): Promise<void> {
    if (busyAction || pageActionRef.current || authoringOperation.current) {
      return;
    }
    setBusyAction(action);
    setError(null);
    setMessage(null);
    try {
      const result = await operation();
      if (mounted.current && activeProject.current === projectId) setMessage(result);
    } catch (reason) {
      if (mounted.current && activeProject.current === projectId) setError(errorMessage(reason, "Report workflow failed."));
    } finally {
      if (mounted.current && activeProject.current === projectId) setBusyAction(null);
    }
  }

  async function handleInspect(file: File): Promise<void> {
    await runAction("inspect", async () => {
      const result = await inspectLlcrResultWorkbook(projectId, file);
      if (preview && preview.preview_id !== result.preview_id) {
        try {
          await cancelLlcrResultPreview(projectId, preview.preview_id);
        } catch (reason) {
          await cancelLlcrResultPreview(projectId, result.preview_id);
          throw reason;
        }
      }
      if (!mounted.current || activeProject.current !== projectId) return null;
      setPreview(result);
      setDecisionDrafts(createLlcrDecisionDrafts(result));
      return null;
    });
  }

  async function handleConfirm(): Promise<void> {
    if (!preview) {
      return;
    }
    await runAction("confirm", async () => {
      const dataset = await confirmLlcrResultImport(projectId, {
        preview_id: preview.preview_id,
        confirmed_by: "Lab User",
        decisions: buildLlcrConfirmationDecisions(preview, decisionDrafts),
      });
      if (!mounted.current || activeProject.current !== projectId) return null;
      setPreview(null);
      setDecisionDrafts({});
      await refresh();
      return `Confirmed LLCR Result Dataset revision ${dataset.revision}.`;
    });
  }

  async function handleCancelPreview(): Promise<void> {
    if (!preview || busyAction) {
      return;
    }
    setBusyAction("cancel");
    setError(null);
    try {
      await cancelLlcrResultPreview(projectId, preview.preview_id);
      if (!mounted.current || activeProject.current !== projectId) return;
      setPreview(null);
      setDecisionDrafts({});
    } catch (reason) {
      if (mounted.current && activeProject.current === projectId) setError(errorMessage(reason, "Unable to cancel the LLCR preview."));
    } finally {
      if (mounted.current && activeProject.current === projectId) setBusyAction(null);
    }
  }


  async function handleUpdateLlcr(): Promise<void> {
    if (authoringOperation.current) return;
    if (!latestDataset || !authoringState) {
      return;
    }
    if (workingCopy) {
      await runAction("llcr", async () => {
        if (!workingCopy.artifact?.sha256) throw new Error("Reload the project report before updating it.");
        const next = await updateWorkingCopyLlcr(projectId, { expected_revision: authoringState.revision,
          expected_sha256: workingCopy.artifact.sha256, dataset_revision_id: latestDataset.dataset_id });
        acceptAuthoringState(next);
        return "LLCR results updated.";
      });
      return;
    }
  }

  async function handleEquipmentUpdate(input?: { file?: File; referencesText?: string }): Promise<void> {
    if (authoringOperation.current || !authoringState) return;

    if (equipmentRequest.current || pageBusyAction) return;
    equipmentRequest.current = true;
    const sequence = ++equipmentSequence.current;
    const isCurrent = () => mounted.current && activeProject.current === projectId && equipmentSequence.current === sequence;
    setBusyAction("equipment-update");
    setEquipmentStatus(null);
    setError(null);
    setMessage(null);
    try {
      if (workingCopy) {
        if (!workingCopy.artifact?.sha256) throw new Error("Reload the project report before updating it.");
        const request = { expected_revision: authoringState.revision, expected_sha256: workingCopy.artifact.sha256 };
        const next = input ? await updateWorkingCopyEquipment(projectId, request, input) : await updateWorkingCopyEquipment(projectId, request);
        if (!isCurrent()) return;
        if ('status' in next) { setEquipmentSourceOpen(true); return; }
        acceptAuthoringState(next);
        setEquipmentSourceOpen(false); setEquipmentFile(null); setEquipmentIds("");
        const updated = next.outputs.at(-1);
        const statistics = updated?.evidence?.statistics;
        setEquipmentResult(statistics && (statistics.unmatched.length || statistics.incomplete.length || statistics.expired.length)
          ? { status: 'completed', project_id: projectId, file_name: updated!.file_name, changed: updated?.output_id !== workingCopy.output_id,
            current_sha256: updated?.artifact?.sha256 || '', archive_path: null, statistics } : null);
        setEquipmentStatus(updated?.output_id === workingCopy.output_id ? "Equipment List Is Up To Date." : "Equipment List Updated.");
        return;
      }

    } catch (reason) {
      if (isCurrent()) {
        if (input) setEquipmentSourceOpen(false);
        setError(errorMessage(reason, "ConnLab could not complete the Equipment List update. In Settings, choose Export diagnostic package and send the ZIP for support."));
      }
    } finally {
      if (isCurrent()) { equipmentRequest.current = false; setBusyAction(null); }
    }
  }

  function handleEquipmentSelection(): void {
    try {
      const input = buildEquipmentSelectionInput(equipmentFile, equipmentIds);
      if (input) void handleEquipmentUpdate(input);
    } catch (reason) {
      setError(errorMessage(reason, "Choose a .docx document or paste equipment IDs."));
    }
  }


  const llcrPreview = preview && <LlcrImportPreviewDialog modal
    preview={preview} drafts={decisionDrafts}
    confirming={busyAction === "confirm"} canceling={busyAction === "cancel"} inspecting={busyAction === "inspect"}
    onReplace={workingCopy ? file => void handleInspect(file) : undefined}
    onCancel={() => void handleCancelPreview()} onConfirm={() => void handleConfirm()}
    onDraftChange={(resultId: string, outcome: LlcrOutcome, overrideReason: string) => setDecisionDrafts(current => ({
      ...current, [resultId]: { outcome, overrideReason },
    }))} />;
  const llcrControls = readiness && <LlcrSection dataset={latestDataset} workingCopy={Boolean(workingCopy)}
    busy={locked} inspecting={busyAction === "inspect"} updating={busyAction === "llcr"}
    updateBlocked={!readiness.canUpdateLlcr || !workingCopy}
    blocker={readiness.llcrUpdateBlocker} onInspect={file => void handleInspect(file)} onUpdate={() => void handleUpdateLlcr()} />;
  const equipmentControls = (<div className="report-workspace-update-row report-workspace-equipment-action">
              <button
                className="primary-action"
                disabled={locked || !workingCopy}
                ref={equipmentTrigger}
                onClick={() => void handleEquipmentUpdate()}
                type="button"
              >
                {busyAction === "equipment-update" ? "Updating..." : "Update Equipment List"}
              </button>
              {equipmentStatus ? (
                <span className="report-workspace-equipment-completion" role="status" aria-label="Equipment List update status">
                  {equipmentStatus}
                </span>
              ) : null}
            </div>);

  const unavailableTarget = preparing && live?.replacement_pending && (!live.can_create || !live.creation_replace_sha256);
  const liveMessage = session.notice?.message || authoringState?.workingRecovery || (session.advisory ?? live?.message) || access.reason ||
    (unavailableTarget ? 'Check the original Word file before saving this draft.' : '');
  const canStart = live && !migrating && !internal && ['new','choose','legacy'].includes(live.status) && !access.locked;
  const canChange = !preparationLocked && !unsaved;
  const customerDraftSource = authoringState?.customer_outputs?.at(-1);

  function reviewTableFormat(button: HTMLButtonElement) {
    if (!canChange || preparing || !authoringState || !workingCopy?.artifact) return;
    const trigger = button.closest('details')?.querySelector('summary') ?? null;
    const request = {expected_revision:authoringState.revision, output_id:workingCopy.output_id,
      output_sha256:workingCopy.artifact.sha256};
    void runAction('authoring', async () => {
      const preview = await previewTableFormat(projectId, request);
      if (mounted.current) setFormatting({request, preview, name:workingCopy.file_name, trigger});
      return null;
    });
  }

  const currentFormat = !!formatting && !preparing && formatting.request.expected_revision === authoringState?.revision
    && formatting.request.output_id === workingCopy?.output_id && formatting.request.output_sha256 === workingCopy.artifact?.sha256;
  function repairTableFormat() {
    if (!canChange || !currentFormat || !formatting) return;
    void runAction('authoring', async () => {
      try {
        const next = await applyTableFormat(projectId, {...formatting.request, preview_sha256:formatting.preview.preview_sha256});
        if (mounted.current) acceptAuthoringState(next);
        return internal?'Table formatting updated in the report.':'Table formatting updated in Word.';
      } finally {
        if (mounted.current) setFormatting(undefined);
      }
    });
  }

  function exportDraft(outputId: string, revision: number) {
    void runAction('download', async () => {
      const response = await downloadReportDraft(projectId, {expected_revision: revision, output_id: outputId});
      if (!response.fileName) throw new Error('The Draft download did not include a report filename.');
      if (mounted.current) downloadBlob(response.blob, response.fileName);
      return null;
    });
  }
  return <PreviewContext.Provider value={previewInputs}><section className="report-workspace-page" aria-busy={session.loading}>
    {viewActive && <ReportHeader identity={identityLabel} back={()=>leave(onBack)}/>}
    {unresolved && (!internal || !!activity.pending) && !liveMessage && activity.review && <LocalEdits review={activity.review}/>}
    {session.loading && <p className={workingCopy ? "report-refresh" : "report-loading"} role="status">Checking project report…</p>}
    {error && !importing && error !== liveMessage && <ErrorMessage message={error} />}
    {message && <p role="status">{message}</p>}
    {(liveMessage || blocked && !session.loading) && <div className="report-live-notice" role={blocked ? 'alert' : 'status'}>
      <span>{liveMessage || (access.locked ? 'This report is protected. Follow the project revision process before editing.' : 'Check the project report before continuing.')}</span>
      {activity.review && <LocalEdits review={activity.review}/>}
      {live?.status==='folder' && <ActionButton icon="folder" type="button" onClick={() => leave(onBack)}>Open project · Folder Actions → Create folder</ActionButton>}
      {blocked && !unresolved && <ActionButton icon="refresh" size="compact" type="button" disabled={!!busyAction || session.loading || modal || worksheetPending}
        onClick={() => {setError(null);session.reload();}}>{unsaved ? 'Reload and discard edits…' : 'Check again'}</ActionButton>}
    </div>}
    {(session.notice?.syncFailed && !unsaved || !!authoringState?.delivery && authoringState.delivery.status !== 'completed' && !workingCopy) && <DeliveryRecovery projectId={projectId}
      disabled={unsaved || !!busyAction || session.loading} reload={session.reload}/>}
    {recovering && <section className="report-entry report-migration">
      <h2>Report recovery</h2>
      <ActionButton icon="folder" variant="primary" disabled={navigationBusy || !!session.notice || (locked && !retainIssued)}
        onClick={e=>showInternal('recovery',e.currentTarget)}>Recover or import…</ActionButton>
      {!!authoringState?.workingRecovery && !access.locked &&
        <ActionButton icon="refresh" disabled={locked} onClick={session.reload}>Retry opening</ActionButton>}
      {authoringState && (live?.issued || authoringState.delivery?.status==='completed') &&
        <DeliveryHistory projectId={projectId} revision={authoringState.revision} versions={live?.history}/>}
    </section>}
    {!internal && !migrating && live?.status==='blocked' && live.versions.length > 0 && <ActionButton icon="clock" variant="quiet" size="compact" disabled={!!busyAction} onClick={() => setHistory(true)}>Version history</ActionButton>}
    {!migrating && live?.status==='legacy' && <section className="report-entry">
      <h2>Previous report found</h2>
      <p>Continue an existing project file below, or place the previous report in the project folder if no report is there.</p>
      <ActionButton icon="file" variant="primary" disabled={locked} onClick={() => void fileAction('migrate')}>Use previous report</ActionButton>
      <ActionButton icon="clock" variant="quiet" size="compact" disabled={!!busyAction} onClick={() => setHistory(true)}>Version history</ActionButton>
    </section>}
    {loadingError && <p role="alert">{loadingError} <ActionButton icon="refresh" onClick={() => void refresh()}>Retry measurement data</ActionButton></p>}
    {!internal && !migrating && <input type="file" accept=".docx" ref={wordPicker} hidden aria-label="Choose internal Word report"
      onChange={event => {
        const file=event.currentTarget.files?.[0];event.currentTarget.value='';
        if(file) void runAction('authoring',async () => {await openWordFile(file);return null;});
      }} />}
    {workingCopy && authoringState && <div className="report-live-editor" onChangeCapture={event => {
      const field=event.target as HTMLElement;
      if (field.matches('input:not([type="search"]),textarea,.wm-fields select')
        && !field.closest('.report-step-import,.report-results-worksheet,.rt-editor,.rt-notes,.report-word-chapter,.report-equipment-editor,.report-editor-picker,.report-workspace-dialog,.customer-content-dialog,.report-draft-name')
        && !field.matches('[aria-label="LLCR result workbook"],[data-wording-scan]')) setToolEdited(true);
    }}>
      <InternalReportMode.Provider value={internal}><VerifiedReadContext.Provider value={session.verified}>
      <ReadingPeerChapter.Provider value={session.readingPeer}><DraftListener.Provider value={internal?session.draftListener:null}>
      <WorksheetImportHost project={projectId} matrix={authoringState.context.matrix_id || undefined}>
      <ReportContentEditor onStepToolPending={setStepToolPending} onActivity={setActivity} externalNotice={session.notice?.message} readOutline={preparation.readOutline} initialChapter={initialChapter} saveRef={saveRef} key={[workingCopy.base_source_id,session.reset].join(':')}
        handledLink={handledLink} setHandledLink={setHandledLink}
        officialCustomerToCheck={officialCustomerForHeaderReview(live?.customer_target ? {
          project_id:projectId,mode:'official',file_name:live.customer_target.file_name,
          file_sha256:live.customer_target.sha256,generated_from_internal_sha256:null,
        } : null,authoringState)}
        projectId={projectId} state={authoringState} step={evidenceStep} onDirtyChange={onDraftChanged}
        reviewOutputStep={reviewOutputStep}
        leaveTool={() => {
          if (toolEdited && !window.confirm('Leave this section and discard unsaved tool inputs?')) return false;
          setToolEdited(false);
          return true;
        }}
        clearToolEdits={()=>setToolEdited(false)}
        revisionEditing={revisionEditing} onRevisionEditingChange={setRevisionEditing}
        onHeldPurpose={onHeldPurpose} onFinderError={setFinderError} navigationBusy={navigationBusy || worksheetPending || session.readingPeer}
        worksheetDisabled={blocked || navigationBusy && !outputOnly || interruptedSave || !!activity.pending || !!activity.readFailed} onWorksheetPendingChange={setWorksheetPending}
        disabled={locked || !!collision || session.readingPeer} onChanged={acceptAuthoringState} beginOperation={beginAuthoringOperation}
        discardInputs={discardInputs}
        onCreationConflict={async(current,trigger)=>{
          const refreshed=await syncLiveReport(projectId);
          if (!mounted.current || refreshed.revision!==current.revision ||
             refreshed.outputs.at(-1)?.output_id!==current.outputs.at(-1)?.output_id ||
             !offerCreationReplacement(refreshed,trigger)) return false;
          acceptAuthoringState(refreshed);
          return true;
        }}
        beginSave={receiptOnly=>((blocked || activity.readFailed || activity.pending) && !receiptOnly) || navigationBusy || modal ? null : acquireOperation()}
        reloadReport={session.reload} protectedOperation={protectedOperation} resultEpoch={session.resultEpoch}
        llcr={llcrControls} equipment={equipmentControls}
        deliveryHistory={<DeliveryHistory projectId={projectId} revision={authoringState.revision} versions={live?.history}/>}
        internalAction={internal?showInternal:undefined} generating={generating} previewing={previewing || !!internalDialog}
        importActions={hasStaleEdits=>internal ? <ActionButton icon="folder" size="compact" disabled={!canChange || hasStaleEdits}
          onClick={e=>showInternal('recovery',e.currentTarget)}>Recover or import…</ActionButton> :
          <ActionButton icon="templates" type="button" disabled={templateImportLocked || hasStaleEdits || !!collision}
          onClick={event=>void preparation.importTemplate(event.currentTarget,equipmentDraftRaw.current)}>Import Word template…</ActionButton>}
        onPrepareAction={prepareAction} toolEdited={toolEdited}
        retainedPreview={<ActionButton icon="file" size="compact" disabled={navigationBusy || worksheetPending || access.locked}
          title="Review the replacement separately. Unsaved inputs are excluded."
          onClick={()=>void fileAction('preview',workingCopy.output_id)}>Preview retained draft</ActionButton>}
        information={preparation.information} showHeader={headerReturn || preparation.headerOutput===workingCopy.output_id}
        showEquipment={preparation.equipmentOutput===workingCopy.output_id} onEquipmentShown={preparation.clearEquipment}
        showImportNotice={preparation.headerOutput===workingCopy.output_id}
        onHeaderShown={() => {
          if (headerReturn) {
            setHeaderReturn(false);
            onHeaderReturned?.();
          }
          preparation.clearHeader();
        }}
        onCompareProject={compareProject}
        templateInformation={<ReportTemplateInformation info={preparation.information} disabled={!canChange}/>}
        projectInformationAction={<>
          <ReportInformationError preparation={preparation}/>
          <ProjectDetails info={preparation.information} number={authoringState.context.dl_number}
            disabled={!canChange} open={onOpenBasicInformation} update={()=>compareProject()} changed={preparation.suggestUpdate}/>
        </>}
        onOpenReportInWord={outputId => void runAction('open-word',async () => {await openReportOutput(projectId,outputId);return null;})}
        fileActions={<>
          {internal ? <ActionButton icon="refresh" variant="quiet" size="compact" disabled={!!busyAction || unresolved || worksheetPending}
            onClick={session.reload}>{unsaved?'Reload and discard edits…':'Reload report'}</ActionButton> : <>
          <ActionButton icon="clock" variant="quiet" size="compact" disabled={!!busyAction} onClick={() => {setHistoryError('');setHistory(true);}}>Version history</ActionButton>
          <ActionButton icon="upload" variant="quiet" size="compact" type="button" disabled={!canChange} onClick={event=>openImport(event.currentTarget)}>Advanced import…</ActionButton>
          </>}
          {!preparing && <ActionButton icon="layout" variant="quiet" size="compact" disabled={!canChange || !workingCopy.artifact}
            onClick={event=>reviewTableFormat(event.currentTarget)}>Repair table formatting…</ActionButton>}
          {!internal && <>
          {!preparing && <ActionButton icon="folder" variant="quiet" size="compact" disabled={!!busyAction} onClick={() => void fileAction('folder')}>Show in folder</ActionButton>}
          {!preparing && <ActionButton icon="archive" variant="quiet" size="compact" disabled={!canChange} onClick={() => void fileAction('backup')}>Back up report</ActionButton>}
          <ActionButton icon="download" variant="quiet" size="compact" type="button" disabled={!!busyAction || unsaved || !!collision || !workingCopy.artifact}
            onClick={() => exportDraft(workingCopy.output_id, authoringState.revision)}>Download Draft</ActionButton>
          {!preparing && customerDraftSource?.parent_output_id === workingCopy.output_id &&
            <ActionButton icon="download" variant="quiet" size="compact" type="button" disabled={!!busyAction || unsaved || !!collision}
              onClick={() => exportDraft(customerDraftSource.output_id, authoringState.revision)}>Download customer Draft</ActionButton>}
          {!preparing && <ActionButton icon="copy" variant="quiet" size="compact" disabled={locked || dirty} onClick={() => void runAction('download',async () => {
            const response=await downloadReportArtifact(workingCopy.download_url);
            if(mounted.current) downloadBlob(response.blob,live?.file_name || workingCopy.file_name);
            return null;
          })}>Export a copy</ActionButton>}
          </>}
        </>} />
      </WorksheetImportHost>
      </DraftListener.Provider></ReadingPeerChapter.Provider></VerifiedReadContext.Provider></InternalReportMode.Provider>
    </div>}
    {authoringState && canStart && <section className="report-entry report-landing" aria-label="Internal Report">
      {live.status==='new' && <ReportPreview state={authoringState} disabled={navigationBusy || modal}/>}
      {authoringState.beginError && <p role="alert">{authoringState.beginError} <ActionButton icon="refresh" type="button" disabled={worksheetPending} onClick={session.reload}>Retry standard template</ActionButton></p>}
      <ReportStart state={authoringState} preparation={preparation} disabled={locked}
        adoptPrevious={() => void runAction('authoring',async () => {
          const prior=live.legacy_source;
          if (prior) acceptAuthoringState(await adoptCurrentReportWorkingCopy(projectId,{
            expected_revision:authoringState.revision,source_mode:prior.source_mode,source_sha256:prior.source_sha256,
          }));
          return null;
        })}
        chooseExisting={() => wordPicker.current?.click()} begin={()=>void fileAction('begin')}/>
    </section>}
    {!recovering && !workingCopy && !session.loading && (evidenceStep || authoringState?.context.matrix_id) && (
      evidenceStep || showWorksheet
        ? <section className="report-entry" aria-label="Test results">
            <ReportResultsChapter key={JSON.stringify([evidenceStep,session.resultEpoch])} projectId={projectId}
              state={authoringState} step={evidenceStep} onPendingChange={setWorksheetPending}
              disabled={navigationBusy || access.locked || interruptedSave} />
          </section>
        : <ActionBar label="Matrix results"><ActionButton icon="reports" onClick={() => setShowWorksheet(true)}>
            6. Test results
          </ActionButton></ActionBar>
    )}
    {!migrating && !workingCopy && authoringState && authoringState.context.matrix_id && <details className="report-entry">
      <summary>Import Group and Step results</summary>
      <StepForceImport projectId={projectId} state={authoringState} disabled={locked} beginOperation={beginAuthoringOperation} onChanged={acceptAuthoringState}/>
      <ElectricalWorkbookImport projectId={projectId} state={authoringState} disabled={locked} beginOperation={beginAuthoringOperation} onChanged={acceptAuthoringState}/>
      {llcrControls}
    </details>}
    {llcrPreview}
    {internalDialog && authoringState && <InternalReportDialog dialog={internalDialog} state={authoringState}
      reviewStep={target=>reviewOutputStep.current?.(target) ?? false}
      locked={(blocked && !retainIssued) || interruptedSave || (generating ? dirty || revisionEditing || worksheetPending ||
        !!activity.pending || !!activity.readFailed : unsaved)} begin={acquireOperation} close={()=>setInternalDialog(undefined)}
      openHistorical={workingCopy && !access.locked ? ()=>{
        setError(null);
        setImporting({trigger:internalDialog.trigger});
        setInternalDialog(undefined);
      } : undefined}
      commit={next=>{
        acceptAuthoringState(next);
        setInternalDialog(undefined);
        if(internalDialog.action==='generate' && next.live?.checked_generation_id &&
          (!next.live.generated_current || next.live.checked_generation_id!==next.live.generation_id))
          setMessage('The original report was generated. That receipt belongs to a previous version or output.');
      }}/>}
    {collision && <ReplaceReportDialog trigger={collision.trigger} busy={!!busyAction} name={collision.name}
      previewWord={()=>liveReportAction(projectId,'preview',collision.revision,collision.outputId)}
      externalChange={collision.externalChange} drift={!!collision.review} cancel={()=>setCollision(undefined)} confirm={()=>void runAction('authoring',async()=>{
        try {
          if (!canChange || collision.revision!==authoringState?.revision || collision.hash!==live?.creation_replace_sha256 ||
              collision.outputId!==workingCopy?.output_id || collision.review!==live.creation_review) throw new Error('The report changed. Check it again before saving.');
          // The replacement flow keeps its own original-Word approval; it
          // must not adopt the worksheet as if this were a new empty report.
          const next=await liveReportAction(projectId,'create',collision.revision,undefined,collision.review,collision.hash);
          if (mounted.current) acceptAuthoringState(next);
          return null;
        } catch (cause) {
          // The project file may have changed while polling was paused in the dialog.
          // Refresh the target before allowing another decision. Never retry the write.
          if (mounted.current && cause instanceof ApiRequestError && cause.status===409) session.reload();
          throw cause;
        } finally {if (mounted.current) setCollision(undefined);}
      })}/>}
    {formatting && <ReportTableFormat internal={internal} review={formatting} busy={!!busyAction} current={currentFormat && (canChange || !!busyAction)}
      close={() => setFormatting(undefined)} apply={repairTableFormat}/>}
    {history && live && <ReportHistory live={live} busy={!!busyAction} canRestore={canChange && !!workingCopy || Boolean(live.can_restore_missing && !access.locked && !session.notice && !unsaved)}
      error={historyError} close={() => setHistory(false)} action={fileAction}/>}
    {importing && authoringState && !preparation.review && <ReportImport projectId={projectId}
      trigger={importing.trigger} template={preparation.information?.template_name} sources={authoringState.sources}
      structured={authoringState.live?.structured_content}
      busy={!!busyAction} close={closeImport} error={error}
      proceed={(source,action)=>void preparation.preview({mode:'import',source,action})}/>}
    {preparation.review && <ReportChangeDialog internal={internal} preparation={preparation} busy={!!busyAction} reload={()=>{closeImport();void session.reload();}}/>}
      {equipmentSourceOpen ? (
        <ReportDialog title="Provide equipment IDs" busy={pageBusyAction === "equipment-update"}
          returnFocusTarget={equipmentTrigger.current} onClose={() => { setEquipmentSourceOpen(false); setEquipmentFile(null); setEquipmentIds(""); }}>
          <p>Choose the equipment ID document or enter the IDs used for this report.</p>
          <label className="report-workspace-file-field">EquipmentID document
            <input accept=".docx" type="file" disabled={pageBusyAction === "equipment-update"}
              onChange={(event) => { setEquipmentFile(event.target.files?.[0] ?? null); setEquipmentIds(""); }} />
          </label>
          <label className="report-workspace-file-field">Equipment IDs
            <textarea value={equipmentIds} disabled={pageBusyAction === "equipment-update"}
              placeholder="One equipment ID per line, or separated by commas"
              onChange={(event) => { setEquipmentIds(event.target.value); setEquipmentFile(null); }} />
          </label>
          {error ? <ErrorMessage message={error} /> : null}
          <div className="report-workspace-action-row">
            <ActionButton type="button" disabled={pageBusyAction === "equipment-update"}
              onClick={() => { setEquipmentSourceOpen(false); setEquipmentFile(null); setEquipmentIds(""); }}>Cancel</ActionButton>
            <button type="button" className="primary-action"
              disabled={pageBusyAction === "equipment-update" || (!equipmentFile && !equipmentIds.trim())}
              onClick={handleEquipmentSelection}>
              {pageBusyAction === "equipment-update" ? "Updating..." : "Update report"}
            </button>
          </div>
        </ReportDialog>
      ) : null}
      {equipmentResult ? (
        <ReportDialog title="Equipment List Needs Review" busy={false} compact
          returnFocusTarget={equipmentTrigger.current} onClose={() => setEquipmentResult(null)}>
          {equipmentResult.statistics.unmatched.length ? <p>Equipment IDs not found in the calibration workbook: {equipmentResult.statistics.unmatched.join(", ")}. Use DG-Q-XXXX or DG-L-XXXX with four digits (e.g., DG-Q-0913). If an ID is correct but missing, add it to the workbook.</p> : null}
          {equipmentResult.statistics.incomplete.length ? <p>Incomplete Information: {equipmentResult.statistics.incomplete.join(", ")}. Complete equipment details and calibration dates.</p> : null}
          {equipmentResult.statistics.expired.length ? <p>Expired Calibration: {equipmentResult.statistics.expired.join(", ")}. Confirm calibration status before using these instruments. Calibration due dates are red in the report.</p> : null}
          <div className="report-workspace-action-row"><ActionButton type="button" onClick={() => setEquipmentResult(null)}>Close</ActionButton></div>
        </ReportDialog>
      ) : null}
    </section></PreviewContext.Provider>;
}


function errorMessage(reason: unknown, fallback: string): string {
  return reason instanceof Error ? reason.message : fallback;
}

function ReplaceReportDialog({trigger,busy:writing,name,externalChange,drift,previewWord,cancel,confirm}:{
  trigger:HTMLElement;busy:boolean;name:string;externalChange?:boolean;drift?:boolean;
  previewWord:()=>Promise<unknown>;cancel:()=>void;confirm:()=>void;
}) {
  const [opening,setOpening]=useState(false);
  const [previewError,setPreviewError]=useState('');
  const busy=writing || opening;
  async function openPreview(button:HTMLButtonElement) {
    if (busy) return;
    setOpening(true);
    setPreviewError('');
    try {await previewWord();}
    catch (cause) {setPreviewError(errorMessage(cause,'Unable to open the preview. Check Word and try again.'));}
    finally {
      setOpening(false);
      window.setTimeout(()=>{if (button.isConnected) button.focus();},0);
    }
  }
  function dismiss() {
    cancel();
    window.setTimeout(()=>{if (trigger.isConnected) trigger.focus();},0);
  }
  return <ReportDialog title="Replace report?" compact focusHeading busy={busy} onClose={dismiss} returnFocusTarget={null}>
    <div className="report-import">
      <p>Project report · <strong>{name}</strong></p>
      {externalChange && <p role="alert">The Word report changed since import. Check the latest file before replacing it.</p>}
      <p>Saving keeps the latest Word file in Version history and replaces it with your draft. Cancel to keep editing the draft.</p>
      {drift && <p>Project details or the template changed. Continuing uses your current edits. Cancel to compare first.</p>}
      <div className="report-workspace-action-row">
        <ActionButton icon="file" type="button" disabled={busy}
          onClick={event=>void openPreview(event.currentTarget)}>Preview in Word</ActionButton>
        <small role="status">{opening?'Opening preview…':'Read-only copy of the proposed report.'}</small>
      </div>
      {previewError && <p role="alert">{previewError}</p>}
      <div className="report-workspace-action-row">
        <ActionButton type="button" disabled={busy} onClick={dismiss}>Cancel</ActionButton>
        <ActionButton icon="archive" variant="primary" type="button" style={{maxWidth:'100%',whiteSpace:'normal'}} disabled={busy} onClick={confirm}>Keep previous version and replace</ActionButton>
      </div>
    </div>
  </ReportDialog>;
}
