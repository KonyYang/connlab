import {ApiRequestError} from '../../api/client';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {PreviewRequest} from '../../api/reportPreview';
import {getWorksheetDrafts,type WorksheetDrafts} from '../../api/resultsWorksheet';
import type {EditedCell} from './ReportVisit';
import type {StepLink} from './stepLink';
import type {WorksheetEdits} from './worksheetEdits';
import {rowKey} from './worksheetReplies';
import {locateTarget} from './worksheetComparison';
import {readBeforeDiscard} from './verifiedRead';

// save_inputs.capture refuses this guard before publication. A transport
// error, a busy project or a rejected plan never has the same meaning.
export function changedWorksheet(cause:unknown) {
  return cause instanceof ApiRequestError && cause.status===409 &&
    cause.detail==='The worksheet changed in another window. Reload before saving.';
}

// After leaving the worksheet, a Purpose autosave can carry an old copy
// of its row versions. Refresh the read guard before submitting *only*
// independent text. Never change an explicit plan, output or signed scope.
export async function bindIndependentText(state:ReportAuthoringState,request:PreviewRequest,
    chapter:string|undefined,scope:string|undefined,signal:AbortSignal) {
  const {matrix_id,worksheet_versions:versions}=request;
  if (!scope || !matrix_id || !chapter || !versions || !state.live?.structured_content ||
      !request.output_sha256 || state.context.matrix_id!==matrix_id || state.revision!==request.expected_revision ||
      request.mode!=='save' || request.current_content || request.worksheet.length || request.chapters.length!==1 || request.token || request.plan_id ||
      request.chapters[0].kind!=='chapter' || request.chapters[0].request.chapter_id!==chapter) return;
  const latest=await getWorksheetDrafts(state.project_id,matrix_id,signal);
  if (!latest.editable || latest.project_id!==state.project_id || latest.matrix_id!==matrix_id ||
      latest.merge_token!==scope || latest.adoption?.basis!==request.output_sha256) return;
  const before=new Map(versions.map(v=>[rowKey(v),v.version]));
  if (before.size!==versions.length || latest.rows.length<versions.length) return;
  const seen=new Set<string>();
  let changed=false;
  for (const row of latest.rows) {
    const key=rowKey(row);
    if (seen.has(key)) return;
    seen.add(key);
    const old=before.get(key) ?? 0;
    // A first entry must be a unique, already displayed Matrix step.
    if (!old && (row.version!==1 || state.context.steps.filter(step=>rowKey(step)===key).length!==1)) return;
    if (!Number.isSafeInteger(row.version) || row.version<=0 || row.version<old ||
        row.version!==old && (row.decision || row.revocation || row.quick_fill || row.retest_review)) return;
    if (row.version>old) changed=true;
    before.delete(key);
  }
  if (!changed || before.size) return;
  request.worksheet_versions=latest.rows.map(({group_id,row_id,step_token,version})=>
    ({group_id,row_id,step_token,version}));
  return true;
}

export type PeerSheet={edits:WorksheetEdits;step:StepLink;cell?:EditedCell;canInstall?:()=>boolean};

// A peer can publish another chapter while this window is still typing.
// The durable row id, version, values and independent execution / test facts
// must survive a complete readback. The new internal document basis may differ.
export function retainedSheet(edits:WorksheetEdits,next:WorksheetDrafts) {
  if (!edits.canRefreshRows || !next.editable || !next.merge_token || next.merge_token!==edits.data.merge_token ||
      next.review_token!==edits.data.review_token || next.project_id!==edits.data.project_id ||
      next.matrix_id!==edits.data.matrix_id || edits.snapshot.size!==next.rows.length) return false;
  const seen=new Set<string>();
  return next.rows.every(row=>{
    const key=rowKey(row);
    const here=edits.snapshot.get(key);
    const prior=here?.saved;
    if (!prior || here?.status || here?.needsRefresh || seen.has(key)) return false;
    seen.add(key);
    return prior.version===row.version && prior.result===row.result && prior.comment===row.comment &&
      prior.observation===row.observation && prior.observation_mode===row.observation_mode &&
      prior.decision?.outcome===row.decision?.outcome && prior.decision?.confirmed_at===row.decision?.confirmed_at &&
      prior.decision?.confirmed_by===row.decision?.confirmed_by;
  });
}

export async function stageOtherChapter(before:ReportAuthoringState,next:ReportAuthoringState,revision:number) {
  if (!next.live?.structured_content || !before.live?.structured_content ||
      next.revision!==revision || revision<=before.revision ||
      before.outputs.at(-1)?.base_source_id!==next.outputs.at(-1)?.base_source_id) return;
  const read=await readBeforeDiscard(before,next);
  if (!read.worksheet || read.outline.chapters.filter(c=>c.number===6).length!==1) return;
  const {worksheet}=read;
  return (latest:PeerSheet)=>{
    if (!latest.canInstall?.() || !locateTarget(worksheet.plan,latest.step) ||
        !retainedSheet(latest.edits,worksheet.drafts)) return;
    return {...read,position:{step:latest.step,cell:latest.cell}};
  };
}
