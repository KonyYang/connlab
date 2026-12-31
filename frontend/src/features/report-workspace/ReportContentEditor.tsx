import {useContext, useImperativeHandle} from 'react';
import {ReportStepTools,useStepTools} from './ReportStepTools';
import {EditorTools} from './EditorTools';
import {type CurrentOutput} from './InternalReportDialog';
import {useCurrentDraft} from './useCurrentDraft';
import {VerifiedReadContext} from './verifiedRead';
import {useReportVisit,type ReportActivity} from './ReportVisit';
import {useEditorHandoff} from './useEditorHandoff';
import {reportAccess} from './reportAccess';
import { useReportChapterViewport } from './useReportChapterViewport';
import './reportChapterViewport.css';
import { ActionBar, ActionButton, IconButton } from "../../components/common/Actions";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { ReportProgress } from "./ReportProgress";
import type {ReportAuthoringState,ReportProjectInformation} from "../../api/reportAuthoring";
import type {ReportStepPlan} from "../../api/reportStepPlan";
import { runtimeLocalStorage } from "../../runtimeEnvironment";
import { DEFAULT_LAB_TEST_TITLE } from "../../api/localIdentity";
import { useCurrentProfile } from "../../currentUser";
import { UiIcon } from "../../components/common/UiIcon";
import { ReportAuthoringPanel } from "./ReportAuthoringPanel";
import { ReportBatchPreparation } from "./ReportBatchPreparation";
import { ReportDocumentReview } from "./ReportDocumentReview";
import { ReportToolsPackageImport } from "./ReportToolsPackageImport";
import { ReportEvidenceResults } from "./ReportEvidenceResults";
import { ReportResultsImport } from "./ReportResultsImport";
import { ReportFactUpdates } from "./ReportFactUpdates";
import { ReportResultUpdate } from "./ReportResultUpdate";
import { ReportPhotoSlots } from "./ReportPhotoSlots";
import { ReportCustomerCopy } from "./ReportCustomerCopy";
import { ReportDelivery } from "./ReportDelivery";
import { ReportNotes } from './ReportNotes';
import { effectiveTestDates } from './wordHeaderValues';
import { hasImportedEquipmentToUpdate, readEquipmentDraftForTemplate, ReportEquipmentEditor } from "./ReportEquipmentEditor";
import {useReportDrafts} from './reportDrafts';
import {useReportSave} from './useReportSave';
import {hasStepIdentity} from './stepLink';
import {useReceiptNavigation} from './useReceiptNavigation';
import type {PreviewRequest} from '../../api/reportPreview';
import { currentCustomerCopy } from "./reportWorkspaceModel";
import { CustomerReportDownload } from "./CustomerReportDownload";
import { getReportChapters, saveWordChapter, type ReportChapter } from "../../api/reportChapters";
import {purposeSessionKey} from "./purposeSession";
import {readPending,clearPending} from "./pendingChapter";
import { tableChapter, showMatrixComparison, useReportTables } from './useReportTables';
import { WordChapterEditor, type ChapterHandle } from "./WordChapterEditor";
import { SamplePreview } from "./SamplePreview";
import { ReportPreview } from "./ReportPreview";
import { editorPreviewScope } from "./previewScope";
import { usePreviewInvalidation } from "./previewInputs";
import type {WorksheetGroup} from '../../api/resultsWorksheet';
import { ReportLayout, ReportSectionPicker } from "./ReportLayout";
import { ConclusionIssues } from "./ChapterFacts";
import { useResultPhotos } from './ResultPhotos';
import { ReportResultsChapter, ResultTool } from "./ReportResultsChapter";
import type { ReportIssueSection } from "./ReportIssueActions";
import { ElectricalWorkbookImport } from "./ElectricalWorkbookImport";
import { StepForceImport } from "./StepForceImport";
import { ReportRevisionRecord } from "./ReportRevisionRecord";
import type {InternalAction} from './InternalReportDialog';
import { DraftReportName } from "./DraftReportName";
import type { EvidencePosition } from "./ReportGroupSteps";
import type { StepLink } from "./StepReportEvidence";
import { WordingImport } from "./WordingImport";
import { ArchivedPurposeTemplates } from "./ArchivedPurposeTemplates";
import "./reportContentEditor.css";

const sections = {
  llcr: "LLCR results", equipment: "Equipment list", photos: "Photos", results: "Test results",
  facts: "Project information", sources: "Sources and decisions", batch: "Batch updates", review: "Document review",
  wordingImport: "Import wording from reports", archivedPurpose: "Archived Purpose templates",
  archivedConclusions: "Archived Conclusions templates",
  progress: "Report progress", consistency: "Check chapter consistency", template: "Template information", notes: "Report notes",
};
type Section = keyof typeof sections;
const dailySections: Section[] = ["llcr", "equipment", "photos", "results", "facts"];
const chapterForTool: Partial<Record<Section, number>> = {llcr:6, results:6, equipment:7, photos:3, facts:4};
function isSection(value: string | null): value is Section {
  return value !== null && Object.prototype.hasOwnProperty.call(sections, value);
}

const standardChapterLabels: Readonly<Record<string, string>> = {
  HEADER: "Header", PURPOSE: "Purpose", CONCLUSIONS: "Conclusions",
  "SAMPLE DESCRIPTION": "Sample description", "TEST DESCRIPTION": "Test description",
  "TEST METHODS / REQUIREMENTS": "Test methods / requirements", "TEST RESULTS": "Test results",
  EQUIPMENTS: "Equipment", EQUIPMENT: "Equipment", "REVISION RECORD": "Revision record",
};

function chapterLabel(title: string) {
  const match = title.match(/^(\d+[.)])\s*(.+)$/);
  if (!match) return { number: undefined, name: title, label: title };
  const [, number, heading] = match;
  const name = standardChapterLabels[heading.toUpperCase().replace(/\s*\/\s*/g, " / ")] ?? heading;
  return { number, name, label: `${number} ${name}` };
}

function ReportActionMenu({ label, trigger, children }: { label: string; trigger: ReactNode; children: ReactNode }) {
  return <details className="report-file-options"
    onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
    }}
    onKeyDown={event => {
      if (event.key !== "Escape" || !event.currentTarget.open) return;
      event.stopPropagation();
      event.currentTarget.open = false;
      event.currentTarget.querySelector("summary")?.focus();
    }}>
    <summary aria-label={label} className="ui-secondary-action" title={label}>{trigger}</summary>
    <div onClick={event => {
      const button = (event.target as Element).closest("button");
      if (!button || button.disabled) return;
      const menu = event.currentTarget.parentElement as HTMLDetailsElement;
      menu.open = false;
      menu.querySelector("summary")?.focus();
    }}>{children}</div>
  </details>;
}

type Props = {
  reviewOutputStep?:RefObject<((step:StepLink)=>boolean)|null>;
  onStepToolPending?:(pending:boolean)=>void;
  internalAction?:(action:InternalAction,trigger:HTMLElement,content?:CurrentOutput)=>void;
  generating?:boolean;
  previewing?:boolean;
  onActivity?:(activity:ReportActivity)=>void;
  externalNotice?:string;
  onCreationConflict?:(current:ReportAuthoringState,trigger:HTMLButtonElement)=>Promise<boolean>;
  discardInputs?:RefObject<(()=>void)|undefined>;
  beginSave?:(receiptOnly?:boolean)=>null|(()=>void);
  resultEpoch?:number;
  reloadReport?:()=>void;
  protectedOperation?: () => (() => void) | null;
  initialChapter?: number;
  projectId: string; state: ReportAuthoringState; disabled: boolean; llcr: ReactNode; equipment: ReactNode;
  onChanged: (state: ReportAuthoringState) => void; beginOperation: () => (() => void) | null;
  saveRef:RefObject<ChapterHandle|null>; importActions:(hasStaleEdits:boolean)=>ReactNode; toolEdited?:boolean;
  onPrepareAction?:(current:ReportAuthoringState,trigger:HTMLButtonElement)=>void;
  retainedPreview?:ReactNode;
  fileActions: ReactNode; onOpenReportInWord: (outputId: string) => void; leaveTool:()=>boolean; clearToolEdits?:()=>void; step?: StepLink | null;
  navigationBusy?:boolean;
  worksheetDisabled:boolean;
  onWorksheetPendingChange:(pending:boolean)=>void;
  onFinderError?:(failed:boolean)=>void;
  onHeldPurpose?:(draft?:{token:string;purposeKey:string})=>void;
  onDirtyChange: (dirty: boolean,retained?:boolean,rawEquipmentDraft?:string|null) => void;
  officialCustomerToCheck?: string | null;
  deliveryHistory?: ReactNode;
  onReuseReport?: (sourceId: string) => void;
  projectInformationAction?: ReactNode;
  templateInformation?: ReactNode;
  readOutline:typeof getReportChapters;
  information?: ReportProjectInformation; showHeader:boolean; showImportNotice?:boolean; onHeaderShown:()=>void;
  showEquipment?:boolean; onEquipmentShown?:()=>void;
  handledLink: string; setHandledLink: (key:string)=>void;
  onCompareProject: (chapter: number) => void;
  revisionEditing: boolean;
  onRevisionEditingChange: (editing: boolean) => void;
};

export function ReportContentEditor({ reviewOutputStep,onStepToolPending,internalAction, generating=false, previewing=false, onActivity, externalNotice, onCreationConflict, discardInputs, beginSave, resultEpoch=0, protectedOperation, reloadReport, readOutline, initialChapter, projectId, state, disabled:workspaceDisabled, navigationBusy=workspaceDisabled, worksheetDisabled, onWorksheetPendingChange, onHeldPurpose, onFinderError, beginOperation, onChanged, llcr, equipment, fileActions, saveRef, importActions, toolEdited, retainedPreview, onPrepareAction, onOpenReportInWord, leaveTool, clearToolEdits, step, onDirtyChange, officialCustomerToCheck, deliveryHistory, onReuseReport, projectInformationAction, templateInformation, onCompareProject, information, showHeader, showImportNotice=showHeader, onHeaderShown, showEquipment, onEquipmentShown, handledLink, setHandledLink, revisionEditing, onRevisionEditingChange }: Props) {
  const output = state.outputs[state.outputs.length - 1];
  const internal=!!state.live?.internal;
  const access = reportAccess(state.live);
  const reportFileName = state.live?.file_name || output.file_name;
  const preparing = state.live?.status==='preparing';
  const replacing = preparing && !!state.live?.replacement_pending;
  const replacement=replacing || !!state.live?.creation_replace_sha256 || (preparing && !!state.live?.selected_legacy);
  const creating = preparing && !replacing;
  const visit=useReportVisit();
  const viewActive=visit?.active ?? true;
  const verified=useContext(VerifiedReadContext);
  const [worksheetRetry,setWorksheetRetry]=useState(0);
  const [worksheetReadFailed,setWorksheetReadFailed]=useState(false);
  const drafts=useReportDrafts(state);
  const shared=replacement?undefined:drafts;
  useLayoutEffect(()=>{
    if (!discardInputs) return;
    discardInputs.current=shared?.discard;
    return ()=>{discardInputs.current=undefined;};
  },[shared,discardInputs]);
  const [composing,setComposing]=useState(false);
  const [worksheetBusy,setWorksheetBusy]=useState(false);
  const worksheetSave=useRef<HTMLButtonElement>(null);
  const interruptedSave = !!state.delivery && state.delivery.status !== 'completed';
  const canCheckChapters = !preparing && !interruptedSave && !!output.artifact;
  const hasNotes = output.issues.length > 0;
  const moreTools: Section[] = ["progress", ...(canCheckChapters ? ["consistency" as const] : []),
    "template", ...(!internal && !interruptedSave ? ["wordingImport" as const] : []),
    ...(!interruptedSave ? ["archivedPurpose" as const] : []), ...(hasNotes ? ["notes" as const] : []), "sources", "batch", "review"];
  const canWriteDraft = replacing ? !!state.live?.can_create && !!state.live.creation_replace_sha256 : state.live?.can_create!==false;
  const [pending,setPending]=useState(()=>readPending(projectId,output.output_id,state.revision));
  useEffect(()=>setPending(readPending(projectId,output.output_id,state.revision)),[projectId,output.output_id,state.revision,preparing]);
  const stale = pending && ((pending.photoGroup && pending.photoGroup.matrix!==state.context.matrix_id) ||
    !!pending.liveWord===preparing || pending.revision!==state.revision ||
    pending.output!==output.output_id || (pending.purposeKey && pending.purposeKey!==
      purposeSessionKey(projectId,output,state.revision,pending.chapter))) ? pending : undefined;
  const origin = [...state.outputs].reverse().find(item => item.operation === 'prepare_base'
    && item.base_source_id === output.base_source_id)?.evidence?.project_information;
  const storageKey = `report-section:${projectId}:${output.base_source_id}`;
  const [requested, setRequested] = useState(verified?.position ? 6 : initialChapter);
  const [selected, setSelection] = useState<string>(() => {
    if (pending && !pending.purposeKey && !stale) return pending.chapter;
    try { return runtimeLocalStorage.getItem(storageKey) || ""; } catch { return ""; }
  });
  const unavailableSelection = (selected === "consistency" && !canCheckChapters) || (selected === "notes" && !hasNotes);
  const selection = unavailableSelection ? "" : selected;
  const [attempt, setAttempt] = useState(0);
  const [planNotice,noticePlan]=useState('');
  const planReport={report_revision:state.revision,report_output_id:output.output_id};
  const planReceipt=useRef<ReportStepPlan|undefined>(undefined);
  const refreshMatrixChapters=useCallback(()=>setAttempt(value=>value+1),[]);
  const [conclusionRefreshAttempt, setConclusionRefreshAttempt] = useState<number>();
  const preferredTitle = useCurrentProfile().profile?.prepared_title ?? DEFAULT_LAB_TEST_TITLE;
  const written=useRef<{revision:number;output:string;chapter?:number} | undefined>(undefined);
  const afterWrite=written.current?.revision===state.revision && written.current.output===output.output_id;
  const initialOutline=verified?.state===state && !attempt ? verified.outline : undefined;
  const [outline, setOutline] = useState<{ output: string; photoRevision?:number; preferredTitle: string; chapters: ReportChapter[]; attempt: number; error?: string }|undefined>(()=>initialOutline && {
    output:output.output_id,preferredTitle,attempt,chapters:initialOutline.chapters,photoRevision:initialOutline.revision,
  });
  useEffect(() => {
    let active = true;
    if (initialOutline) return;
    readOutline(projectId, output.output_id, state.revision).then(result=>{
      if (!active) return;
      const expected=written.current;
      const applied=planReceipt.current;
      if (applied && (result.output_id!==output.output_id || result.revision!==state.revision ||
          result.chapters.some(item=>(item.number===4 || item.number===5) &&
            (item.matrix_id!==undefined && item.matrix_id!==applied.matrix_id ||
              item.matrix_revision!==undefined && item.matrix_revision!==applied.revision))))
        throw new Error('The report or Matrix changed while refreshing the edited plan. Reopen the current report.');
      planReceipt.current=undefined;
      if (afterWrite && (result.output_id!==output.output_id || result.revision!==state.revision ||
          !result.chapters.length || (expected?.chapter!==undefined &&
            result.chapters.filter(item=>item.number===expected.chapter).length!==1))) {
        throw new Error('The report outline does not match the saved report. Check the current version and reload.');
      }
      setOutline({output:output.output_id,preferredTitle,attempt,chapters:result.chapters,
        photoRevision:result.output_id===output.output_id ? result.revision : undefined});
    }).catch(error=>{
        if (active) setOutline(current => ({
          output: output.output_id, preferredTitle, attempt,
          chapters: current?.output === output.output_id ? current.chapters : [],
          error: error instanceof Error ? error.message : "Unable to read the Word outline.",
        }));
    });
    return () => { active = false; };
  }, [projectId, output.output_id, state.revision, preferredTitle, attempt, readOutline, resultEpoch,afterWrite]);
  const currentChapters = outline?.output === output.output_id ? outline.chapters : undefined;
  const { chapters, options, numberCounts } = useMemo(() => {
    const chapters = currentChapters ?? [];
    const numberCounts = new Map<number, number>();
    const options = chapters.map(item => {
      if (item.number !== null) numberCounts.set(item.number, (numberCounts.get(item.number) ?? 0) + 1);
      return { id: item.id, ...chapterLabel(item.title) };
    });
    if (!chapters.some(item => item.number !== 0)) {
      options.push(...dailySections.map(id => ({ id, label: sections[id], name: sections[id], number: undefined })));
    } else if (!numberCounts.has(6) && (state.context.matrix_id || step)) {
      options.push({id: "results", ...chapterLabel("6. Test results")});
    }
    return { chapters, options, numberCounts };
  }, [currentChapters, state.context.matrix_id, step]);
  const header = chapters.find(item => item.number === 0);
  const firstBodyChapter = chapters.find(item => item.number !== 0);
  const linkKey = step ? JSON.stringify([step.matrix, step.group, step.row, step.token]) : "";
  const equipmentJump = showEquipment && chapters.find(item => item.number === 7);
  const lastStep = useRef(verified?.position?.step ?? step);
  const [issueTarget, setIssueTarget] = useState<StepLink>();
  const evidencePosition: EvidencePosition = useRef(null);
  const [group, setGroup] = useState<WorksheetGroup>();
  // Parked wording has its own tab-scoped recovery and blocks replacement
  // while held. Other unsaved chapters must be restored before navigation.
  const canOpenResults = !showHeader && !showEquipment && (!!shared || !pending || !!stale || !!pending.purposeKey);
  const fromStep = canOpenResults && (requested === undefined || requested === 6) && linkKey && linkKey !== handledLink;
  const openResults = fromStep || (requested === 6 && canOpenResults);
  const resultsFallback = openResults && currentChapters && !numberCounts.has(6);
  const ambiguousResults = openResults && (numberCounts.get(6) ?? 0) > 1;
  const requestedChapter = requested !== undefined && (!!shared || !pending || !!stale || openResults) && numberCounts.get(requested) === 1
    ? chapters.find(item => item.number === requested) : undefined;
  const chapter = resultsFallback || ambiguousResults ? undefined : (showHeader && header)
    || equipmentJump
    || (fromStep && chapters.find(item => item.number === 6))
    || requestedChapter
    || chapters.find(item => item.id === selection)
    || (isSection(selection) && chapters.find(item => item.number === chapterForTool[selection]))
    || (!isSection(selection) && (origin || state.live) && chapters.find(item => item.number === 0))
    || (!isSection(selection) && firstBodyChapter) || undefined;
  const [customer, setCustomer] = useState(interruptedSave);
  const [importChapter,setImportChapter] = useState<1|2>(1);
  const [importNotice, setImportNotice] = useState(false);
  useEffect(() => {
    if (showImportNotice && origin?.mode === "similar" && hasNotes) setImportNotice(true);
  }, [showImportNotice, origin?.mode, hasNotes]);
  const releaseReviewStart = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (customer) releaseReviewStart.current?.focus();
  }, [customer]);
  const heading=useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (showHeader && customer) { setCustomer(false); return; }
    if (currentChapters && requested !== undefined && !ambiguousResults) {
      setRequested(undefined);
      setHandledLink(linkKey);
    }
    if (resultsFallback || (chapter && (requestedChapter || showHeader || equipmentJump || (fromStep && chapter.number===6)))) {
      const id = chapter?.id ?? "results";
      setSelection(id);
      setHandledLink(linkKey);
      try {runtimeLocalStorage.setItem(storageKey,id);} catch { /* Storage is optional. */ }
      if (showHeader) {
        heading.current?.focus({preventScroll:true});
        onHeaderShown();
      }
      if (equipmentJump) onEquipmentShown?.();
    }
  },[currentChapters,requested,requestedChapter,showHeader,onHeaderShown,equipmentJump,onEquipmentShown,customer,fromStep,chapter,ambiguousResults,resultsFallback,storageKey,linkKey,setHandledLink]);
  const section: Section = resultsFallback ? "results" : isSection(selection) ? selection : "llcr";
  const activeId = ambiguousResults ? "" : chapter?.id ?? section;
  const currentTool=!chapter && moreTools.includes(section) ? sections[section] : undefined;
  const chapterViewportRef = useReportChapterViewport(customer ? undefined : activeId);
  const appendicesInTools = !internal && chapters.some(item => item.number !== null && item.number >= 3 && item.number <= 7);
  const desktopOptions = appendicesInTools ? options.filter(option => option.number) : options;
  const extraChapters = appendicesInTools ? options.filter(option => !option.number) : [];
  const needsFreshOutline = (chapter?.number===2 && attempt===conclusionRefreshAttempt) ||
    ((chapter?.number===4 || chapter?.number===5) && attempt>0);
  const inactiveEditor=useRef<ChapterHandle>(null);
  const [chapterDirty, setDirty] = useState(false);
  const tables = useReportTables({drafts:shared,projectId,state,disabled:workspaceDisabled,beginOperation,onChanged});
  const photos = useResultPhotos({drafts:shared,state,pending:stale ? undefined : pending,saveRef,onDirtyChange,
    onChanged,beginOperation,clear:()=>setPending(undefined)});
  const [equipmentRows,setEquipmentRows]=useState<import('./equipmentRows').EquipmentRow[]>();
  const rawEquipment=useMemo(()=>({current:readEquipmentDraftForTemplate(projectId,state)?.raw ?? null}),[shared,projectId]);
  const equipmentDraft=useMemo(()=>shared && readEquipmentDraftForTemplate(projectId,state),[shared,state,chapterDirty,chapter?.id]);
  const dirty = chapterDirty || tables.dirty || photos.dirty || !!shared?.dirty || !!equipmentDraft;
  function planBlocked(chapterId?:string) {
    if (drafts.problem || drafts.stale || stale || externalNotice)
      return drafts.problem || externalNotice || 'Review earlier unsaved edits before changing the plan.';
    if (toolEdited) return 'Finish editing the data tool before changing the plan.';
    // Only the cells consumed by this action may be cleared. A new report
    // revision cannot inherit unverified positions, photos or chapter text.
    const other=Object.values(drafts.entries).find(d=>!d.table || d.chapter!==chapterId);
    if (other || photos.dirty || equipmentDraft || (!shared && (chapterDirty || tables.dirty)))
      return 'Save your changes to '+(other?.title || (photos.dirty?'photos':'the report'))+
        ' before changing the plan. Your input is retained.';
  }
  const tableLocked = tables.dirty && (!chapter || !tableChapter(chapter));
  useLayoutEffect(()=>{
    if (!tables.dirty) return;
    onDirtyChange(true);
    return ()=>onDirtyChange(false);
  },[tables.dirty,onDirtyChange]);
  useLayoutEffect(()=>{
    if (!tables.dirty) return;
    const handle={save:tables.save,discardPending:tables.discard};
    saveRef.current=handle;
    return ()=>{if (saveRef.current===handle) saveRef.current=null;};
  },[tables.dirty,tables.save,tables.discard,saveRef]);
  const [finderError,setFinderError] = useState(false);
  const reportFinderError = useCallback((failed:boolean)=>{
    setFinderError(failed);
    onFinderError?.(failed);
  },[onFinderError]);
  const [retained,setRetained] = useState(false);
  // A different chapter can be inspected without saving or rebasing the draft.
  // Only its own editor may commit the outstanding Purpose edits.
  const held = !shared && !stale && pending?.purposeKey && pending.chapter!==chapter?.id ? pending : undefined;
  const disabled = workspaceDisabled || access.locked || !!held;
  useLayoutEffect(()=>{
    onHeldPurpose?.(held?.purposeKey ? {token:held.token,purposeKey:held.purposeKey} : undefined);
    return ()=>onHeldPurpose?.(undefined);
  },[held,onHeldPurpose]);
  const [savedHeaderOutput, setSavedHeaderOutput] = useState<string>();
  const [progressSlot,setProgressSlot]=useState<HTMLDivElement|null>(null);
  const worksheetReview=useRef<{revision:number;epoch:number;token:string;coverage?:string;merge?:string;
    versions?:PreviewRequest['worksheet_versions']}|null>(null);
  const outdatedConclusion = useRef<number | null>(null);
  const [coverageToken,setCoverageToken]=useState('');
  const recordReview=useCallback((token:string,coverage?:string,rechecking=false,versions?:PreviewRequest['worksheet_versions'],merge?:string)=>{
    // Signatures can change independently of Word. Refresh Chapter 2 on its
    // next visit, not for every edit or loading transition in the worksheet.
    const previous = worksheetReview.current;
    const lastCoverage = previous?.revision===state.revision ? previous.coverage : undefined;
    if (rechecking || (coverage!==undefined && lastCoverage!==undefined && coverage!==lastCoverage)) {
      outdatedConclusion.current=state.revision;
    }
    if (coverage!==undefined) setCoverageToken(coverage);
    worksheetReview.current={revision:state.revision,epoch:resultEpoch,token,coverage:coverage ?? lastCoverage,versions,merge};
  },[state.revision,resultEpoch]);
  const [prepareError, setPrepareError] = useState('');
  const equipmentChapter = chapter?.number === 7;
  const equipmentPending = hasImportedEquipmentToUpdate(state);
  const headerPending = !!header?.header?.pending;
  const canSaveChapter = tables.dirty || (dirty && !equipmentChapter) || (chapter?.number === 0 && headerPending);
  const updateDirty = useCallback((value: boolean,retained?:boolean,rawEquipmentDraft?:string|null) => {
    if (tables.dirty || photos.dirty) return;
    setDirty(value);
    setRetained(!!retained);
    if (value) setSavedHeaderOutput(undefined);
    if (rawEquipmentDraft!==undefined) rawEquipment.current=rawEquipmentDraft;
    if (!shared || (rawEquipmentDraft!==undefined && !shared.dirty))
      onDirtyChange(value,retained,rawEquipmentDraft);
  }, [onDirtyChange,tables.dirty,photos.dirty,shared,rawEquipment]);
  useLayoutEffect(()=>{
    if (!shared) return;
    onDirtyChange(dirty,!shared.localFiles && !shared.problem && !(equipmentChapter && chapterDirty && !retained),
      shared.dirty || !equipmentChapter?undefined:rawEquipment.current);
  },[dirty,chapterDirty,retained,equipmentChapter,shared,shared?.entries,shared?.problem,onDirtyChange]);
  const editingPurpose = (chapter?.number===1 || chapter?.number===2) && !!chapter.wording;
  const wordingTitle = chapter?.number===2 ? 'Conclusions' : 'Purpose';
  const parkedTitle = chapters.find(item=>item.id===held?.chapter)?.number===2 ? 'Conclusions' : 'Purpose';
  const canNavigate = !composing && !photos.dirty && !navigationBusy && !revisionEditing && !finderError &&
    (shared ? !(equipmentChapter && chapterDirty && !retained) : (!dirty || !!held || tables.dirty ||
    (editingPurpose ? retained : preparing && !disabled && !equipmentChapter)));
  async function flush() {
    if (!canSaveChapter) return state;
    const saved=await saveRef.current?.save();
    if (saved) setPending(undefined);
    return saved;
  }
  async function prepare(trigger:HTMLButtonElement) {
    if (equipmentChapter && dirty && !tables.dirty) return;
    setPrepareError('');
    let current = await flush();
    if (!current) return;
    if (preparing && headerPending && chapter?.number !== 0) {
      const release = beginOperation();
      if (!release) return;
      try {
        const currentOutput = current.outputs.at(-1)!;
        const outline = await getReportChapters(projectId, currentOutput.output_id, current.revision);
        const nextHeader = outline.chapters.find(item => item.number === 0);
        if (nextHeader?.header?.pending) {
          current = await saveWordChapter(projectId, currentOutput.output_id, current.revision, nextHeader.id,
            [], undefined, undefined, nextHeader.header.source_sha256);
          onChanged(current);
        }
      } catch (error) {
        setPrepareError(error instanceof Error ? error.message : 'Unable to update the report header.');
        return;
      } finally {
        release();
      }
    }
    // Signing a row does not bump the Word revision. Carry the worksheet's
    // current review token, including an explicit reset after a withdrawal.
    const reviewed=worksheetReview.current;
    if (reviewed?.revision===current.revision && current.live) {
      current={...current,live:{...current.live,worksheet_review:reviewed.token || undefined}};
    }
    onPrepareAction?.(current,trigger);
  }
  async function choose(value: string, target?: StepLink) {
    if (!canNavigate || !leaveTool()) return;
    handoff.setResumeCell(undefined);
    if (value==="wordingImport") setImportChapter(chapter?.number===2 ? 2 : 1);
    if (!shared && editingPurpose && !tables.dirty) {
      const saved = readPending(projectId,output.output_id,state.revision);
      if (dirty && saved?.purposeKey!==purposeSessionKey(projectId,output,state.revision,chapter.id)) {
        setPrepareError("Save or copy "+wordingTitle+" before switching. This browser could not retain the draft.");
        return;
      }
      setPrepareError('');
      setPending(saved);
    } else if (!shared && dirty && !held && !tables.dirty && !await flush()) return;
    if (stepTools.session?.expanded) stepTools.close(!stepTools.session.changed);
    setCustomer(false);
    setImportNotice(false);
    setSavedHeaderOutput(undefined);
    setLocateResult(undefined);
    if (outdatedConclusion.current===state.revision && chapters.some(item=>item.id===value && item.number===2)) {
      outdatedConclusion.current=null;
      // Keep the chapter list mounted while refreshing the automatic conclusion.
      setConclusionRefreshAttempt(attempt+1);
      setAttempt(attempt+1);
    }
    setRequested(undefined);
    setIssueTarget(target);
    setHandledLink(linkKey);
    setSelection(value);
    try { runtimeLocalStorage.setItem(storageKey, value); } catch { /* Storage is optional. */ }
  }
  const props = { projectId, state, disabled, beginOperation, onChanged };
  const stepTools=useStepTools(onStepToolPending);
  const evidenceTools = useRef<HTMLDivElement>(null);
  const [locateResult,setLocateResult] = useState<{id:string}>();
  const toolProps = { ...props, disabled: disabled || dirty };
  function sectionButton(id: string, name: string, number?: string) {
    const blocked = id === "consistency" && (disabled || dirty || !!stale);
    return <button key={id} type="button" disabled={!canNavigate || blocked} className={number ? "report-numbered-chapter" : undefined}
      aria-current={activeId === id ? "true" : undefined} onClick={() => choose(id)}>
      {number && <span className="report-chapter-number">{number}</span>}<span>{name}</span>
    </button>;
  }
  function content(section: Section) {
    switch (section) {
      case "llcr": return llcr;
      case "equipment": {
        const evidence = output.evidence;
        const stats = evidence?.statistics;
        const source = evidence?.selection_sha256 ? "Project EquipmentID.docx"
          : state.sources.find(item => item.source_id === evidence?.equipment_source_id)?.file_name
            || (evidence?.references_text ? "Entered equipment IDs" : undefined);
        return <><h3>Equipment list</h3>{stats && <div>
          {source && <p>Source: {source}</p>}
          <p>Equipment rows filled: {stats.filled}</p>
          {stats.unmatched.length > 0 && <p>Missing from the calibration workbook: {stats.unmatched.join(", ")}</p>}
          {stats.incomplete.length > 0 && <p>Incomplete equipment details: {stats.incomplete.join(", ")}</p>}
          {stats.expired.length > 0 && <p>Calibration expired: {stats.expired.join(", ")}</p>}
        </div>}{equipment}</>;
      }
      case "photos": return <ReportPhotoSlots {...toolProps} onChooseSources={() => choose("sources")} />;
      case "facts": return <ReportFactUpdates {...toolProps} />;
      case "sources": return <ReportAuthoringPanel projectId={projectId} sharedState={state} onReuseReport={onReuseReport} disabled={disabled || dirty || interruptedSave} onOperationStart={beginOperation} onChanged={onChanged} />;
      case "batch": return <ReportBatchPreparation {...toolProps} />;
      case "review": return <ReportDocumentReview key={resultEpoch} {...toolProps} />;
      case "wordingImport": return <WordingImport backLabel={importChapter===2 ? "Back to Conclusions" : "Back to Purpose"} projectId={projectId} onCandidateDone={clearToolEdits} onChange={()=>setAttempt(value=>value+1)}
        back={()=>void choose(chapters.find(item=>item.number===importChapter)?.id ?? "template")}/>;
      case "archivedConclusions":
      case "archivedPurpose": return <ArchivedPurposeTemplates chapter={section==="archivedConclusions" ? 2 : 1} projectId={projectId} changed={()=>setAttempt(value=>value+1)}/>;
      case "progress": return <ReportProgress key={resultEpoch} state={state} info={information} chapters={chapters}
        disabled={disabled || !canNavigate || interruptedSave} choose={choose} />;
      case "consistency": return <ReportDelivery key={resultEpoch} {...toolProps} chapterLinks={chapterLinks} onOpenSection={openReviewSection} consistencyOnly />;
      case "template": {
        const reference = origin?.mode === "similar" && state.sources.find(source => source.source_id === output.base_source_id);
        return <>{reference && <p>Imported report · {reference.file_name}</p>}
          {templateInformation}{projectInformationAction}</>;
      }
      case "notes": return <><h3>Report notes</h3><ul>{[...new Set(output.issues)].map(issue => <li key={issue}>{issue}</li>)}</ul></>;
      case "results": return <>
        <ReportEvidenceResults {...props} />
        {!internal && <details><summary>Import measurements</summary><ReportResultsImport {...props} /></details>}
        <ResultTool label="Import Tools result package"><ReportToolsPackageImport {...props} /></ResultTool>
        <ReportResultUpdate {...props} locate={locateResult} />
      </>;
    }
  }
  const [allWorkbooks,setAllWorkbooks] = useState(false);
  function locateEvidence(tool:'force'|'electrical'|'llcr'|'results'|'sources',resultId?:string) {
    if (tool === 'sources') { choose(tool); return; }
    if (internal && lastStep.current) {
      stepTools.open(lastStep.current,group,tool);
      if (resultId) setLocateResult({id:resultId});
      return;
    }
    setAllWorkbooks(true);
    const section = evidenceTools.current?.querySelector<HTMLElement>('[data-tool="' + tool + '"]');
    const details = section?.matches('details') ? section : section?.querySelector('details');
    details?.setAttribute('open','');
    requestAnimationFrame(()=>details?.querySelector('summary')?.focus());
    if (resultId) setLocateResult({id:resultId});
  }
  function applyPlan(next:ReportStepPlan,updated?:ReportAuthoringState,step?:StepLink) {
    if (!updated) return;
    const target=next.target;
    lastStep.current=step ?? (target?{projectId,matrix:next.matrix_id,group:target.group_id,row:target.row_id,token:target.step_token}:null);
    handoff.setResumeCell(undefined);
    setIssueTarget(step);
    setWorksheetRetry(n=>n+1);
    noticePlan(next.warning ?? '');
    planReceipt.current=next;
    if (chapter?.number!=null && numberCounts.get(chapter.number)===1) setRequested(chapter.number);
    onChanged({...updated,live:{...updated.live!,generated_current:false}});
    refreshMatrixChapters();
  }
  function resultsContent() {
    // The older Word editor keeps its workbook tools inside this chapter.
    const metrics = new Set(group?.rows.flatMap(row => row.metrics ?? []));
    const all = allWorkbooks || toolEdited;
    const electrical = ['llcr','cr','ir','dwv'].some(metric=>metrics.has(metric));
    const contentOnlySave = saving.lastReceipt?.revision === state.revision && saving.lastReceipt.plan.content_only;
    return <div ref={evidenceTools} className="report-step-tools">
      <ReportResultsChapter key={JSON.stringify([linkKey,resultEpoch,worksheetRetry,issueTarget])} projectId={projectId} state={state} step={fromStep ? step : handoff.resumeCell?.step ?? issueTarget ?? lastStep.current}
        startAtTarget={!fromStep && !!(issueTarget || handoff.resumeCell)}
        onStepChange={(selected,next)=>{ lastStep.current=selected; setGroup(next); }}
        onDataTools={internal?selected=>stepTools.open(selected,group):undefined}
        disabled={worksheetDisabled} onPendingChange={onWorksheetPendingChange}
        photoEditor={chapter?.number===6 && (chapter.result_photos || chapter.result_photos_warning) ? {
          chapter,state,photos,product:information?.fields.find(item=>item.label==='Product')?.value,
          disabled:disabled || tableLocked || (!shared && chapterDirty) || !!stale || interruptedSave || !!toolEdited ||
            !chapterReady || outline?.photoRevision!==state.revision || numberCounts.get(6)!==1,
        } : undefined}
        coverageToken={coverageToken} reportSave={{slot:null,progressSlot,reloadReport,onApplied:onChanged,onReview:recordReview,
          canInstallPeer:shared?.canInstallPeer,onCellFocus:handoff.onCellFocus,onCellLeave:internal?handoff.onCellLeave:undefined,
          recordInput:handoff.recordInput,onCellEdit:handoff.onCellEdit,resumeCell:handoff.resumeCell,
          onResume:restoring ? handoff.onResume : undefined,
          generating,
          expectedWord:afterWrite && !contentOnlySave && state.live?.status==='current' && output.artifact ?
            {basis:output.artifact.sha256,file:state.live.file_name} : undefined,
          onReadError:setWorksheetReadFailed,uncertain:!!externalNotice || saving.checkReceipt || saving.rereadRequired,
          onMatrixMove:refreshMatrixChapters,planBlocked:planBlocked(),planReport,applyPlan,
          onReviewBasis:chapters.filter(c=>c.number===5).length===1 ? ()=>void choose(chapters.find(c=>c.number===5)!.id) : undefined,
          onBusy:setWorksheetBusy,onEdit:saving.markWorksheetEdit,onAuthored:saving.recordAuthored,
          blocked:dirty || held?internal?'Review the draft before replacing manual report text':'Review the draft before replacing manual Word text':stale?'Check earlier edits first':toolEdited?'Finish editing the tool first':
            interruptedSave?'Recover the interrupted save first':!chapterReady?internal?'Check the current report headings first':'Check the current Word headings first':undefined}}
        evidence={{...toolProps, position:evidencePosition, onLocate: locateEvidence}} />
      {chapter?.number===6 && <ReportNotes chapter={chapter} caption="Chapter 6" drafts={shared}
        disabled={disabled || tableLocked || !!stale || interruptedSave || !!toolEdited ||
          !chapterReady || numberCounts.get(6)!==1}/>}
      {!internal && <><div hidden={!all && !metrics.has('force')}>
        <ResultTool tool="force" label="Mating and unmating force workbook"><StepForceImport {...toolProps} /></ResultTool>
      </div>
      <div hidden={!all && !electrical} data-tool="electrical" className="report-measurements"><ElectricalWorkbookImport {...toolProps} /></div>
      <details hidden={!all && !metrics.has('llcr') && selection!=='llcr'} data-tool="llcr" open={selection === "llcr" || undefined}><summary>LLCR dataset and readings</summary>
        <fieldset className="report-context-actions" disabled={dirty}>{content("llcr")}</fieldset></details>
      <details data-tool="results" open={selection === "results" || undefined}><summary>Other test results and evidence</summary>
        {!all && <ActionButton icon="tools" size="compact" onClick={()=>setAllWorkbooks(true)}>Show all workbook tools</ActionButton>}
        <fieldset className="report-context-actions" disabled={dirty}>{content("results")}</fieldset></details></>}
    </div>;
  }
  async function refreshHeaderSources(item: ReportChapter) {
    const current = await getReportChapters(projectId, output.output_id, state.revision);
    const fresh = current.chapters.find(candidate => candidate.id === item.id);
    if (current.output_id !== output.output_id || current.revision !== state.revision || !fresh?.header ||
        fresh.header.source_sha256 === item.header?.source_sha256 ||
        fresh.blocks.length !== item.blocks.length || fresh.blocks.some((block, i) => block.id !== item.blocks[i].id)) return false;
    setOutline(previous => previous?.output === current.output_id
      ? {...previous, chapters:previous.chapters.map(chapter => chapter.id === item.id ? fresh : chapter)}
      : previous);
    return true;
  }
  function chapterContent(item: ReportChapter) {
    if (tableChapter(item)) return tables.render(item,disabled || !!stale || interruptedSave || !!toolEdited,
      internal && state.live?.structured_content && state.context.matrix_id && !item.table_notice && item.number &&
      numberCounts.get(item.number)===1 && item.blocks.filter(block=>block.kind==='table').length===1 ? {
        matrix:state.context.matrix_id,report:planReport,currentGroup:lastStep.current?.group,blocked:planBlocked(item.id),
        go:target=>void choose(chapters.find(c=>c.number===6)?.id ?? 'results',{
          projectId,matrix:state.context.matrix_id,group:target.group_id,row:target.row_id,token:target.step_token,
        }),
        applied:applyPlan,
      }:undefined);
    if (item.number === 8 && state.live?.file_name) {
      const successor = access.successorOnly && !interruptedSave && !held && !!protectedOperation;
      return <ReportRevisionRecord key={output.output_id + ':' + state.revision} {...props} chapter={item} drafts={shared}
        beginOperation={successor ? protectedOperation : beginOperation}
        canAddRevision={!preparing && !dirty} onEditingChange={onRevisionEditingChange}
        disabled={(disabled && !successor) || interruptedSave || (!shared && dirty) || !!stale || !!toolEdited
          || (!preparing && state.live.status !== 'current') || !!state.live.busy
          || numberCounts.get(8) !== 1} />;
    }
    if (item.number === 7) return <><ReportEquipmentEditor key={item.id+':'+output.output_id+':'+state.revision} {...props} chapter={item} unified={!!shared}
      datesTested={shared && header ? effectiveTestDates(header,shared.chapter(header.id)?.edits) : undefined}
      readOnly={numberCounts.get(7) !== 1} onLocalRows={setEquipmentRows}
      disabled={disabled || tableLocked || interruptedSave || !!stale} onDirtyChange={updateDirty} />
      <ReportNotes chapter={item} drafts={shared} disabled={disabled || tableLocked || interruptedSave || !!stale || numberCounts.get(7)!==1}/></>;
    const editor = <WordChapterEditor key={item.id} {...props} drafts={shared} disabled={(disabled && saving.automatic!=='typing') || tableLocked || !!stale || photos.dirty} saveRef={tables.dirty || photos.dirty ? inactiveEditor : saveRef} chapter={item} onDirtyChange={updateDirty}
      compareSamples={item.number === 3 ? () => onCompareProject(3) : undefined}
      onFinderError={item.number===1 ? reportFinderError : undefined}
      checkBasis={item.number === 1 && canCheckChapters ? () => choose("consistency") : undefined}
      compareDisabled={disabled || dirty || interruptedSave || !!stale}
      refreshHeaderSources={item.header ? () => refreshHeaderSources(item) : undefined}
      onChanged={updated => {
        setPending(undefined);
        if (!preparing && item.number === 0) setSavedHeaderOutput(updated.outputs.at(-1)?.output_id);
        onChanged(updated);
      }} />;
    const tools: Partial<Record<number, Section[]>> = { 3: ["photos", "facts"], 4: ["facts"], 5: ["facts"] };
    return <>
      {item.number === 2 && !!item.result_issues?.length &&
        <ConclusionIssues issues={item.result_issues} disabled={!canNavigate}
          locate={!state.context.matrix_id || (numberCounts.get(6) ?? 0)>1 ? undefined : issue=>
            choose(chapters.find(entry=>entry.number===6)?.id ?? 'results', {
              projectId, matrix:state.context.matrix_id!, group:issue.group_id, row:issue.row_id, token:issue.step_token,
            })}/>}
      {item.number === 6 && resultsContent()}
      {item.number === 6 ? <details><summary>{internal?'Report chapter text':'Word chapter text'}</summary>{editor}</details> : editor}
      {!internal && item.number === 0 && savedHeaderOutput === output.output_id && <p role="status">Header saved.</p>}
      {item.number === 0 && officialCustomerToCheck && <p role="status">
        The report header changed. Check the header in {officialCustomerToCheck} before delivery.
      </p>}
      {tools[item.number ?? 0]?.map(id => <details key={id} open={selection === id || undefined}><summary>{sections[id]}</summary><fieldset className="report-context-actions" disabled={dirty}>{content(id)}</fieldset></details>)}
    </>;
  }
  const chapterLinks = new Map<number,() => void>();
  for (const item of chapters) {
    if (item.number !== null && numberCounts.get(item.number) === 1) {
      chapterLinks.set(item.number,() => choose(item.id));
    }
  }
  function openReviewSection(target: ReportIssueSection) {
    if (target === "conclusions") {
      const open = chapterLinks.get(2);
      return open ? open() : choose("consistency");
    }
    return choose(target === "project" ? "template" : target);
  }
  const chapterTitle = chapter && chapterLabel(chapter.title).label;
  const customerCopy = currentCustomerCopy(state);
  const hasCustomerCopy = !!customerCopy;
  const savedCustomer = !customer && !preparing && state.live ? customerCopy : undefined;
  const reviewDelivery = () => {
    if (!leaveTool()) return;
    setImportNotice(false);
    setCustomer(true);
  };
  const chapterReady=outline?.output===output.output_id && outline.preferredTitle===preferredTitle &&
    outline.attempt===attempt && !outline.error;
  const chapterBlocked=disabled || !!stale || tables.stale || !chapterReady ||
    (preparing ? !!toolEdited || !canWriteDraft || (equipmentChapter && dirty && !tables.dirty) : !canSaveChapter);
  const photoBlocked=disabled || !photos.canSave || photos.busy;
  const previewScope=editorPreviewScope({
    state,chapters,drafts,equipment:equipmentChapter,equipmentRaw:rawEquipment.current,
    worksheetReview:()=>worksheetReview.current?.revision===state.revision ? worksheetReview.current.token : undefined,
    worksheetVersions:()=>worksheetReview.current?.revision===state.revision && worksheetReview.current.epoch===resultEpoch
      ? worksheetReview.current.versions : undefined,
  });
  const navigateReceipt=useReceiptNavigation(activeId,chapterViewportRef,choose,cell=>handoff.setResumeCell(cell));
  useImperativeHandle(reviewOutputStep,()=>target=>{
    const results=chapters.find(item=>item.number===6);
    if (!canNavigate || !results || numberCounts.get(6)!==1 || target.projectId!==projectId ||
        target.matrix!==state.context.matrix_id) return false;
    navigateReceipt(results.id,target);
    return true;
  });
  const independentText=internal && chapter?.number===1 && numberCounts.get(1)===1 && !headerPending &&
    !stale && !held && !toolEdited && !revisionEditing && !drafts.stale && !drafts.problem &&
    Object.keys(drafts.entries).length===1 && drafts.chapter(chapter.id) ? chapter.id : undefined;
  const saving=useReportSave({independentText,worksheetScope:worksheetReview.current?.revision===state.revision &&
    worksheetReview.current.epoch===resultEpoch ? worksheetReview.current.merge : undefined,editorLocked:!!disabled,viewActive,expired:!!externalNotice,chaptersReady:chapterReady && outline?.photoRevision===state.revision,
    state,scope:previewScope,chapters,drafts,begin:beginSave ?? beginOperation,navigate:navigateReceipt,reloadReport,navigationBusy,
    onCreationConflict,refreshHeader:header?()=>refreshHeaderSources(header):undefined,
    onChanged:(next,changedHeader,fresh)=>{
      const saved=next.outputs.at(-1);
      if (saved && fresh) {
        setOutline({output:saved.output_id,photoRevision:next.revision,preferredTitle,attempt,chapters:fresh});
        if (chapter?.number===null) {
          const found=fresh.filter(item=>item.number===null && item.title===chapter.title);
          if (found.length===1) setSelection(found[0].id);
        }
      }
      if (saved) written.current={revision:next.revision,output:saved.output_id,
        chapter:chapter?.number!=null && numberCounts.get(chapter.number)===1 ? chapter.number : undefined};
      // Photo insertions can change Word block IDs. Resolve the same unique
      // chapter in the new outline, without relying on the old block ID.
      if (chapter?.number!==undefined && chapter.number!==null && numberCounts.get(chapter.number)===1) {
        setRequested(chapter.number);
      }
      setEquipmentRows(undefined);
      if (changedHeader) setSavedHeaderOutput(next.outputs.at(-1)?.output_id);
      onChanged(next);
    }});
  const sourceOnly=access.locked || !!state.live?.busy;
  const readFailed=saving.rereadRequired || (!!saving.lastReceipt && (!!outline?.error || worksheetReadFailed));
  const handoff=useEditorHandoff({onActivity,revision:state.revision,matrix:state.context.matrix_id,
    entries:drafts.entries,chapters,equipment:equipmentRows ?? equipmentDraft?.rows,steps:state.context.steps,inResults:currentChapters && !outline?.error ? chapter?.number===6 || !!resultsFallback : undefined,
    dirty:dirty || saving.worksheetEdited,
    pending:saving.pendingRequestId,saving:saving.busy,readFailed,
    problem:externalNotice || (readFailed?'Report saved. Reload report to check the current content.':undefined),
    lastReceipt:saving.lastReceipt});
  // An explicit Matrix jump has priority even when its URL is identical
  // to the first visit. Resume editing is a separate user action.
  const wasActive=useRef(viewActive);
  useLayoutEffect(()=>{
    const returning=viewActive && !wasActive.current;
    wasActive.current=viewActive;
    if (!returning || !visit) return;
    const resume=visit.resume.current;
    visit.resume.current=false;
    if (visit.activity.holdTarget || !canNavigate || externalNotice || saving.pendingRequestId || readFailed || saving.busy ||
        numberCounts.get(6)!==1) return;
    const explicit=hasStepIdentity(window.location.search) && step;
    const cell=explicit ? {step:explicit,field:'result' as const} : resume && handoff.editing;
    if (!cell || cell.step.matrix!==state.context.matrix_id) return;
    if (chapter?.number!==6) {
      void choose(chapters.find(item=>item.number===6)!.id,cell.step);
    }
    handoff.setResumeCell({...cell});
  });
  const restoring=handoff.restoring && saving.currentReceipt && !!saving.lastReceipt?.plan.word_changed &&
    !saving.lastReceipt.data.missing;
  const saveBlocked=restoring || readFailed || saving.checkReceipt || worksheetDisabled || sourceOnly || (!internal && !!toolEdited) || !!revisionEditing || !!stale ||
    interruptedSave || composing || !chapterReady || worksheetBusy || (preparing && !canWriteDraft);
  const needsSave=dirty || saving.worksheetEdited || headerPending;
  const customerBlocked = disabled || dirty || revisionEditing || headerPending || !!stale || !!toolEdited ||
    (internal && (needsSave || saving.busy || saving.checkReceipt || readFailed ||
      !!state.live?.content_migration_available && !state.live?.structured_content));
  const releaseBlocked = customerBlocked || (internal && (!state.live?.generated_current || state.live.generated_working_copy));
  const emphasizeRelease = !releaseBlocked && !interruptedSave;
  const filenameReview=internal && state.live?.filename_review;
  const current=useCurrentDraft({state,drafts,saving,independentText,active:internal && !!shared && viewActive && !customer && !previewing,
    saveButton:worksheetSave,blocked:!!saveBlocked,dirty,headerPending,equipment:rawEquipment.current,generating,
    generate:(trigger,content)=>internalAction?.('generate',trigger,content)});
  const generatingNow=generating || current.preparing;
  const generateBlocked=filenameReview || (!saving.automatic && (saveBlocked || saving.busy)) ||
    !!shared?.stale || !!shared?.problem || state.live?.imported_revision || generatingNow;
  usePreviewInvalidation([activeId,held,photos.draft,tables.draft,drafts.entries,drafts.problem,chapterDirty,chapterBlocked,photoBlocked,
    resultEpoch,header,revisionEditing,toolEdited]);
  const importButton=importActions(!!stale || !!shared?.stale);
  const templateName=origin?.template_origin?.file_name ?? (origin?.mode==='similar'
    ? state.sources.find(source=>source.source_id===output.base_source_id)?.file_name
    : origin?.template?.file_name);
  const templateDirectory=origin?.template_origin?.directory;
  const customerActions=!preparing && <CustomerReportDownload key={output.output_id} live={state.live} primary={!customerBlocked && !interruptedSave && !hasCustomerCopy}
        disabled={customerBlocked || interruptedSave || !output.artifact} begin={beginOperation} changed={onChanged}
        source={output.artifact ? {kind:'working',project:projectId,name:reportFileName, identity:{expected_revision:state.revision,
          output_id:output.output_id,output_sha256:output.artifact.sha256,temperature_result_ids:(state.results || []).filter(r =>
            r.kind === 'temperature' && r.result_id && state.applied_result_ids?.includes(r.result_id)).map(r => r.result_id!)}} : undefined}
        renderActions={generate => <ActionBar label="Customer report and release" className="report-release-actions">
          {generate}
          {savedCustomer && <ReportCustomerCopy key={JSON.stringify([savedCustomer.output_id,coverageToken,resultEpoch])}
            checkOnly projectId={projectId} state={state} disabled={customerBlocked || interruptedSave}
            beginOperation={beginOperation} onChanged={onChanged} onOpenSection={openReviewSection} />}
          <ActionButton icon="reports" type="button" variant={emphasizeRelease && hasCustomerCopy ? 'primary' : 'secondary'}
            disabled={releaseBlocked} title={access.label || (internal && !state.live?.generated_current?'Generate Report before reviewing for release.':undefined)} onClick={reviewDelivery}>Review for release…</ActionButton>
        </ActionBar>}/>;
  const saveAction=<ActionBar label="Report changes" className="report-save-controls">
        <ActionButton ref={worksheetSave} icon={creating?'file':'save'} variant={internal?'secondary':creating || dirty || headerPending || chapter?.number===6?'primary':'secondary'}
          aria-keyshortcuts={internal || chapter?.number===6 || section==='results'?'Control+S':undefined}
          title={internal?'Save in ConnLab · Ctrl+S':undefined}
          disabled={saveBlocked} busy={saving.busy} onClick={event=>void saving.save(event.currentTarget)}>
          {saving.busy?'Saving report…':creating?'Create report':'Save report'}
        </ActionButton>
      </ActionBar>;
  const templateSource=<div className="report-editor-template">
          <div className="report-editor-import">{!internal && importButton}</div>
          {templateName && <div className="report-editor-template-source" aria-label="Template source">
            <small>Template</small>
            <span title={templateName}>{templateName}</span>
            {templateDirectory
              ? <details className="report-editor-template-path">
                <summary title={templateDirectory}>{templateDirectory}</summary>
              </details>
              : <small>Original path not recorded</small>}
          </div>}
        </div>;
  const documentName=<div className="report-editor-document-name">
              <small>{internal?(state.live?.issued?'Issued report':'Project content'):'Internal report'}
                {access.label && <> · <b>{access.label}</b></>}{preparing && <> · <b>{replacing?'Changes not saved to Word':'Not created yet'}</b></>}
                {internal && <> · {state.live?.generated_current?'Word output generated':state.live?.generated_name?'Previous Word output':'Word output not generated'}</>}
              </small>
              <span title={reportFileName}>{reportFileName}</span>
            </div>;
  const savedFile=savedCustomer && <section className="report-editor-document" aria-label="Saved customer report">
            <div className="report-editor-document-name">
              <small>Customer report</small>
              <span title={savedCustomer.file_name}>{savedCustomer.file_name}</span>
            </div>
            <IconButton icon="file" size="standard"
              label={'Open customer report in Word: ' + savedCustomer.file_name} title="Open customer report in Word"
              disabled={customerBlocked || interruptedSave} onClick={() => onOpenReportInWord(savedCustomer.output_id)} />
          </section>;
  const toolList=<>{fileActions}
              {extraChapters.length > 0 && <div className="report-section-tools report-extra-chapters">
                {extraChapters.map(option => sectionButton(option.id, option.name))}
              </div>}
              <div className="report-section-tools">{moreTools.map(id =>
                id==="archivedPurpose" && (chapter?.number===2 || section==="archivedConclusions")
                  ? sectionButton("archivedConclusions",sections.archivedConclusions) : sectionButton(id, sections[id]))}</div></>;
  const tools=<ReportActionMenu label="More tools" trigger={<><UiIcon name="tools" />More tools <UiIcon name="chevron-down" /></>}>
{toolList}</ReportActionMenu>;
  const reportActions=<ActionBar label={internal?'Report actions':'Internal Word actions'}>
            {!customer && (replacement ? retainedPreview :
              <ReportPreview state={state} navigate={navigateReceipt} viewActive={viewActive}
              onSave={shared && !saveBlocked && !internal ? saving.save : undefined} scope={previewScope} chapters={chapters} onPlan={saving.onPlan} sourceOnly={sourceOnly}
              disabled={interruptedSave || composing || revisionEditing ||
                (!sourceOnly && (!!stale || !!tables.stale || !chapterReady || (!internal && !!toolEdited) || worksheetDisabled || worksheetBusy))}/>)}
            {(creating || filenameReview) && <DraftReportName key={'name:' + output.output_id + ':' + state.revision} state={state} header={header}
              disabled={disabled || !!stale || !!toolEdited || dirty || interruptedSave || revisionEditing || !chapterReady ||
                !!filenameReview && (saving.worksheetEdited || saving.busy || saving.checkReceipt || worksheetBusy)}
              beginOperation={beginOperation} onChanged={onChanged} />}
            {internal ? <>
              <ActionButton icon="file-export" variant="primary" size="compact" disabled={generateBlocked || !internalAction}
                title={filenameReview?'Edit the proposed filename before generating Word.':'Generate a Word copy from the current content.'}
                onClick={e=>void current.output(e.currentTarget)}>{generatingNow?'Generating…':'Generate Report'}</ActionButton>
              {state.live?.generated_current && !needsSave && <ActionButton icon="file" size="compact" disabled={navigationBusy}
                title={state.live.generated_name}
                aria-label="Open Word output"
                aria-description={state.live.generated_working_copy?'Draft · Not for release':undefined}
                onClick={()=>onOpenReportInWord(output.output_id)}>
                Open Word output{state.live.generated_working_copy && <span className="current-output-kind">Draft</span>}
              </ActionButton>}
            </> : <ActionButton type="button" icon="file" size="standard" disabled={preparing || disabled || !!stale || !!toolEdited || dirty}
              aria-label="Open report in Word" title={access.locked ? access.label : replacing?'Use Preview retained draft to view the last saved draft in Word':preparing?'Create the report before opening it in Word':'Edit the project report in Word'}
              onClick={() => onOpenReportInWord(output.output_id)}>Open report in Word</ActionButton>}
            </ActionBar>;
  return <section className="report-editor" data-current-report={internal || undefined} aria-label="Internal report editor"
    onKeyDown={event=>{
      const input=event.target;
      if (!event.ctrlKey || event.altKey || event.shiftKey || event.metaKey || event.key.toLowerCase()!=='s' ||
          !(input instanceof HTMLElement) || (!internal && (!(input instanceof HTMLTextAreaElement) ||
          !input.dataset.field || !input.closest('.c6-grid')))) return;
      event.preventDefault();
      // Do not turn an IME, menu or dialog action into a second save.
      if (!viewActive || customer || event.repeat || event.nativeEvent.isComposing || event.keyCode===229 ||
          composing || saving.busy || input.hasAttribute('aria-activedescendant') ||
          document.querySelector('[aria-modal="true"],dialog[open]')) return;
      if (internal && !headerPending && input.matches('.c6-grid textarea[data-field]') && current.persistCells()) return;
      worksheetSave.current?.click();
    }}
    data-report-viewport={viewActive && !customer || undefined}
    data-chapter-viewport={customer ? undefined : chapter?.number ?? (section==='results' ? 6 : undefined)}
    onCompositionStartCapture={()=>setComposing(true)} onCompositionEndCapture={()=>setComposing(false)}>
    <header className="report-editor-file" data-internal={internal || undefined}>
      {internal ? <div className="current-report-toolbar">
        {!customer && chapter?.number===6 && <strong className="current-editor-title">{chapterTitle}</strong>}
        {!customer && <ReportSectionPicker options={options} activeId={activeId} disabled={!canNavigate} choose={choose} currentTool={currentTool}/>}
        {reportActions}
        {!customer && <EditorTools>
          <div className="current-tool-group" aria-label="Project content">
            <strong>Project content</strong>
            {importButton}
            {saveAction}
            {saving.receiptFeedback}
            {deliveryHistory}
            <details><summary>Report details</summary>{templateSource}{documentName}</details>
          </div>
          <div className="current-tool-group" aria-label="Output and delivery">
            <strong>Output and delivery</strong>
            {customerActions}
            {savedFile}
          </div>
          <div className="current-tool-group" aria-label="Report tools">
            <strong>Report tools</strong>
            {toolList}
          </div>
        </EditorTools>}
      </div> :
      <div className="report-editor-filename">
        {templateSource}
        <div className="report-editor-documents">
          <div className="report-editor-document">
            {documentName}
            {reportActions}
          </div>
          {savedFile}
        </div>
      </div>}
    </header>
    {internal && (access.successorOnly || state.live?.imported_revision) && <div className="report-live-notice">
      {state.live?.imported_revision && <span>Imported published report · Save your edits, then add a revision in Chapter 8 before generating Word.</span>}
      {chapter?.number!==8 && chapterLinks.has(8) &&
        <ActionButton size="compact" icon="edit" disabled={!canNavigate} onClick={chapterLinks.get(8)}>Start a new revision</ActionButton>}
      {!chapterLinks.has(8) && chapterReady && <span>Check the revision record. A unique Chapter 8 is required.</span>}
    </div>}
    {shared?.stale && <div role="alert">Earlier edits belong to another report version. Review and copy them before discarding.
      <details><summary>Earlier draft</summary><textarea readOnly value={shared.stale}/></details>
      <button type="button" onClick={()=>{if(window.confirm('Discard these earlier edits?')) shared.discardEarlier();}}>Discard earlier edits…</button>
    </div>}
    {shared?.problem && <div role="alert">{shared.problem}
      <button type="button" onClick={shared.persist}>Retry draft storage</button></div>}
    {stale && <div role="alert">Earlier unsaved edits to {stale.title} belong to another report version. Discard them to edit this version.{!stale.purposeKey && ' Local photo files must be reselected.'}
      <button onClick={()=>{if(window.confirm('Discard these earlier edits?')){clearPending(projectId,stale.token);setPending(readPending(projectId,output.output_id,state.revision));}}}>Discard earlier edits…</button>
    </div>}
    {!customer && preparing && state.live?.legacy_source && <p className="report-live-notice">
      Earlier project file · {state.live.legacy_source.file_name}. Select More tools → Advanced import → Project folder.
    </p>}
    {!customer && importNotice && hasNotes && <div className="report-live-notice" role="status">
      <span>Check the wording and test methods brought in from the historical report.</span>
      <button type="button" className="report-editor-link" disabled={!canNavigate}
        onClick={() => choose("notes")}>Review imported content</button>
    </div>}
    {customer ? <div className="report-editor-detail"><button ref={releaseReviewStart} type="button" className="report-editor-link" disabled={navigationBusy} onClick={() => {if (leaveTool()) setCustomer(false);}}>Back to report content</button>
      <ReportCustomerCopy key={resultEpoch} {...props} {...(interruptedSave && protectedOperation && !held
        ? {disabled:false,beginOperation:protectedOperation} : {})} chapterLinks={chapterLinks} onOpenSection={openReviewSection} />{deliveryHistory}</div>
      : outline?.output !== output.output_id ? <div className="report-editor-detail report-outline-loading"><p role="status">{internal?'Reading report chapters…':'Reading Word chapters…'}</p>{deliveryHistory}</div>
      : <ReportLayout title={chapters.length ? internal ? "Report chapters" : "Word chapters" : "Report content"}
          options={options} desktopOptions={desktopOptions} activeId={activeId} disabled={!canNavigate} choose={choose}
          currentTool={currentTool} toolbarPicker={internal}
          tools={internal ? undefined : tools}>
        <section className="report-editor-detail" ref={chapterViewportRef} tabIndex={0}
          aria-label={chapterTitle ?? (section === "progress" || section === "consistency" ? undefined : sections[section])}>
          {chapter && <header className="report-section-heading">
            <h2 ref={heading} tabIndex={-1} className="report-editor-chapter-title">{chapterTitle}</h2>
            {(chapter.number===3 || showMatrixComparison(chapter)) && <ActionBar label="Chapter actions" className="report-chapter-heading">
              {chapter.number===3 && <SamplePreview key={output.output_id+':'+state.revision}
                disabled={disabled || !!stale || !!toolEdited || !chapterReady || interruptedSave}
                getEditor={()=>saveRef.current}/>}
              {showMatrixComparison(chapter) && <ActionButton icon="columns" size="compact" type="button"
                disabled={disabled || dirty || interruptedSave} onClick={() => onCompareProject(chapter.number!)}>Compare with Matrix</ActionButton>}
            </ActionBar>}
          </header>}
          {!internal && deliveryHistory && <div key={'delivery-history-' + activeId} className="report-chapter-history">{deliveryHistory}</div>}
          {outline?.output === output.output_id && outline.error && <p role="status">{internal?'Report':'Word'} outline unavailable. <ActionButton icon="refresh" size="compact" type="button" disabled={disabled} onClick={() => setAttempt(value => value + 1)}>Retry {internal?'report':'Word'} outline</ActionButton></p>}
          {!outline.error && !firstBodyChapter && !chapter && <p>No chapter headings were identified in this {internal?'report':'Word report'}. Its report tools are available below.</p>}
          {ambiguousResults ? <p role="alert">Multiple Test results chapters found. Check the {internal?'report':'Word'} headings and select a chapter.</p>
            : needsFreshOutline && outline.attempt!==attempt ? <p role="status">{internal?'Reading report chapters…':'Reading Word chapters…'}</p>
            : needsFreshOutline && outline.error ? null
            : chapter ? chapterContent(chapter) : section === "results" ? resultsContent() : content(section)}
        </section>
      </ReportLayout>}
    {internal && stepTools.session && <ReportStepTools tools={stepTools} state={state}
      disabled={disabled || customer || !!stale || interruptedSave} addSource={()=>{
        stepTools.close(); void choose('sources');
      }} contents={{
        force:<ResultTool tool="force" label="Mating and unmating force workbook"><StepForceImport {...props}/></ResultTool>,
        electrical:<div data-tool="electrical" className="report-measurements"><ElectricalWorkbookImport {...props}/></div>,
        llcr:<ResultTool tool="llcr" label="LLCR dataset and readings">{llcr}</ResultTool>,
        measurements:<ResultTool tool="measurements" label="Import measurements"><ReportResultsImport {...props}/></ResultTool>,
        results:<ResultTool tool="results" label="Reference a report or import selected results">
          {!state.sources.some(source=>source.role==='evidence') && <p>Add the related report as a source before selecting its scope.</p>}
          {content("results")}
        </ResultTool>,
      }}/>}
    <footer className="report-save-bar" hidden={customer}>
      <div ref={setProgressSlot} className="c6-progress-slot"/>
      {!internal && customerActions}
      {held && <button type="button" className="report-editor-link" disabled={!canNavigate}
        onClick={()=>choose(held.chapter)}>Return to unsaved {parkedTitle}</button>}
      {tables.error && <span role="alert">{tables.error}</span>}
      {planNotice && <span role="alert">{planNotice}</span>}
      {photos.problem && <span role="alert">{photos.problem}</span>}
      {photos.storageError && <span role="alert">Photo recovery is unavailable. Save before leaving.</span>}
      {!internal && photos.dirty && <span role="status">{preparing ? 'Unsaved photos · Draft only' : 'Unsaved photos'}</span>}
      {!internal && shared && !saving.busy && !saving.checkReceipt && (dirty || saving.worksheetEdited) && !saving.currentReceipt &&
        <span role="status">Unsaved changes</span>}
      {!customer && !saving.busy && (!internal && restoring
        ? <span role="status">Written to Word · Restoring worksheet…</span>
        : saving.feedback)}
      {current.issue && !saving.needsReview && <span role="alert">{current.issue}</span>}
      {!internal && !customer && !restoring && !saving.busy && saving.receiptFeedback}
      {readFailed && !saving.rereadRequired && <span role="alert">Report saved. Check the current content.
        {outline?.error && <span> {outline.error}</span>}
        <button type="button" className="report-editor-link" disabled={navigationBusy}
          onClick={()=>{if (outline?.error) setAttempt(value=>value+1); else setWorksheetRetry(value=>value+1);}}>Reload report</button>
      </span>}
      {!customer && !saving.busy && !saving.checkReceipt && saving.conflictNotice}
      {!internal && shared?.localFiles && <span role="status">Reselect local photos after reopening.</span>}
      {!shared && dirty && !photos.dirty && <span role="status">{tables.dirty ? 'Unsaved report tables' : equipmentChapter ? 'Update equipment info before continuing.' :
        editingPurpose && retained ? 'Unsaved '+wordingTitle+' in this tab' : preparing ? 'Unsaved changes' : 'Save the internal report before continuing.'}</span>}
      {!dirty && equipmentPending && <span role="status">Review the equipment IDs in Chapter 7.</span>}
      {prepareError && <span role="alert">{prepareError}</span>}
      {!internal && !dirty && !preparing && headerPending && (chapter?.number === 0
        ? <span role="status">{internal?'Save report to update the header.':'Save report to update the Word header.'}</span>
        : <button type="button" className="report-editor-link" disabled={!canNavigate} onClick={() => choose(header!.id)}>Review updated header</button>)}
      {!held && !dirty && !prepareError && creating && !equipmentPending && <span className="report-wide-only">Create the Word file in the project folder.</span>}
      {!internal && !dirty && !preparing && toolEdited && <span role="status">Finish editing this tool before continuing.</span>}
      {shared ? !internal && saveAction : photos.dirty ? <ActionBar label="Photo changes" className="report-save-controls">
        <ActionButton variant="quiet" size="compact" icon="undo" disabled={photos.busy}
          onClick={()=>{if (window.confirm('Discard the unsaved photo changes in this group?')) photos.discard();}}>
          Discard photos…
        </ActionButton>
        <ActionButton icon="save" variant="primary" disabled={photoBlocked} busy={photos.busy}
          onClick={()=>void photos.save()}>{photos.busy?'Saving photos…':'Save photos'}</ActionButton>
      </ActionBar> : <ActionBar label="Report changes" className="report-save-controls">
        {preparing && dirty && !equipmentChapter && <ActionButton icon="edit" variant="quiet" size="compact" type="button" aria-label="Keep changes" title="Keep changes in the draft without writing to Word" disabled={disabled} onClick={()=>void flush()}>Keep changes</ActionButton>}
        <ActionButton ref={worksheetSave} icon={creating ? "file" : "save"} type="button" variant={preparing || canSaveChapter ? 'primary' : 'secondary'}
          aria-keyshortcuts={chapter?.number===6 || section==='results'?'Control+S':undefined}
          disabled={chapterBlocked}
          aria-label={creating ? 'Create report' : 'Save report'}
          onClick={event=>void (preparing ? prepare(event.currentTarget) : flush())}>{creating ? 'Create report' : 'Save report'}</ActionButton>
      </ActionBar>}
    </footer>
  </section>;
}
