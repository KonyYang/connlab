import {confirmExecution,type TestedSnapshot,type TestedRow,type TestedInput} from '../../api/tested';
import {beginProgressChange,resultChanged} from '../../api/reportEvidenceChanges';
import type {TestGroup} from '../../api/client';
import type {WorksheetWord} from '../../api/resultsWorksheet';
import type {compareGroup} from './worksheetComparison';
import type {ConfirmTarget} from './worksheetConfirmations';
import type {Entry,WorksheetEdits} from './worksheetEdits';
import {rowKey,rowValues,sameText} from './worksheetReplies';
import {quickHints,type QuickStatus} from './worksheetQuick';
import {decisionFor,temperatureByStep,type DirectDecision} from './worksheetCurrent';

export type Confirmation={
  direct?:boolean;
  edits:WorksheetEdits; word:WorksheetWord; projection:Map<string,Entry>;
  comparison:ReturnType<typeof compareGroup>; targets?:ConfirmTarget[];
  groups:Map<string,{targets?:ConfirmTarget[];comparison:ReturnType<typeof compareGroup>}>;
  exception?:string; signer:string; locked:boolean; flush?:(signal:AbortSignal)=>Promise<void>; onEdit?:(state:'changed')=>void;
};

export const unavailable:QuickStatus={preview:false,eligible:false,confirmed:false,temperature:false,
  revision:-1,managementRevision:-1,scope:''};

export function statuses(view:Confirmation|undefined,data:TestedSnapshot|undefined,
    items:Map<string,TestedRow>|undefined,results?:Map<string,TestGroup>|null,ready=true,sourceTokens?:ReadonlyMap<string,string>) {
  const state=new Map<string,QuickStatus>();
  const readings=temperatureByStep(view?.edits.data.temperature_checks,sourceTokens);
  view?.groups.forEach(({targets,comparison},id)=>{
   const group=results?.get(id);
   const facts=new Map(group?.steps.map(step=>[rowKey(step),step]));
   (view.comparison===comparison?view.targets:targets)?.forEach(({key,signed,reason},index)=>{
    const row=items?.get(key);
    const fact=facts.get(key);
    const match=comparison.rows[index];
    const entry=view.projection.get(key);
    const saved=entry?.saved;
    const scope=row && data?.scopes?.[row.group_id];
    const reading=readings.get(key);
    const temperature=!!reading || !match.step.sample_note && /^t(?:emp(?:erature)?)?[- ]?rise$/i.test(match.step.test.trim()) &&
      /^EIA-364-70D$/i.test(match.step.method?.trim() ?? '') && /^\d+(?:\.\d+)?\s*A$/i.test(match.step.condition?.trim() ?? '');
    // Original Word protection belongs to the existing cell/target logic.
    // Execution and engineering eligibility use current project and round facts.
    const clean=!!(row && scope && !data?.read_only && !row.blocked && !row.restriction && row.eligible!==false &&
      !entry?.needsRefresh && !entry?.uncertainWrite &&
      !saved?.quick_issue && !saved?.retest_review && !fact?.retest_id && !fact?.retest_review &&
      !group?.management?.review && !match.step.execution_issue);
    const currentReading=!!(view.direct && reading?.source_token && !reading.issue);
    const preview=!!(ready && clean && !reading?.after_retest && view.exception!==key && !row?.skip_next && !row?.confirmation_issue && group && fact && group.status!=='on_hold' && group.status!=='stopped' &&
      !fact.reported_fail && !fact.verified_fail && !fact.pending && !fact.body_basis_review &&
      (temperature ? fact.linked && (!fact.evidence_review_required || currentReading) : !fact.linked) && reason!=='Duplicate step');
    const roundPending=!!fact?.retest_id;
    // A Tested response can flag an outstanding retest before Test Status
    // arrives. Do not promote an older standalone decision in that gap.
    const reviewCurrent=roundPending || !!fact?.retest_review ||
      !!(view.direct && !fact && row?.confirmation_issue) ||
      !!(saved?.tested_confirmation && row && (!row.effective_tested || row.confirmation_issue));
    const confirmed=!!(clean && !entry?.status && signed && !reviewCurrent);
    state.set(key,{direct:view.direct,reading,preview,roundPending,reviewCurrent,resultConflict:fact?.result_conflict,
      eligible:preview && !!row?.effective_tested && row.state==='tested',
      confirmed,temperature,revision:data?.revision ?? -1,managementRevision:data?.management_revision ?? -1,scope:scope ?? ''});
   });
  });
  return (key:string)=>state.get(key) ?? unavailable;
}

// Freeze the visible cells before draining the autosave queue. Never sign a
// replacement value arriving during the flush, even if it has a newer version.
export async function checkResults(project:string,group:string,data:TestedSnapshot,view:Confirmation,
  status:(key:string)=>QuickStatus,signal:AbortSignal,selection?:TestedRow,decision?:DirectDecision) {
  const {edits,signer,targets,comparison}=view;
  const review=edits.data.review_token;
  const scope=data.scopes?.[group];
  if(!signer) throw new Error('Check the project leader before confirming current results.');
  if(!scope || !review || !targets?.length || data.management_revision==null || view.locked)
    throw new Error('Check the current worksheet and progress before confirming.');
  await view.flush?.(signal);
  signal.throwIfAborted();
  const snapshot=edits.snapshot;
  const rows:TestedInput[]=targets.flatMap(({key,current,proposal},index)=>{
    if(key===view.exception || selection && rowKey(selection)!==key) return [];
    const before=view.projection.get(key);
    const now=snapshot.get(key);
    if (view.direct && !selection && (now?.status==='conflict' || now?.status==='rejected' ||
        now?.status==='failed' || now?.needsRefresh)) return [];
    if(now?.status || !!before!==!!now || (now && !sameText(current,now.value)) ||
       (!before?.status && before?.saved?.version!==now?.saved?.version) || now?.needsRefresh)
      throw new Error('The worksheet changed. Review the current input before confirming.');
    const state=status(key);
    if(view.direct && !selection && state.confirmed && data.rows.some(row=>rowKey(row)===key && row.effective_tested)) return [];
    const hints=decision ? {} : quickHints(state,comparison.rows[index].step,before,current,!!proposal,review);
    const value={...rowValues(current),...hints};
    if(hints.result) Object.assign(value,{observation:hints.result,observation_mode:'result'});
    const input:TestedInput={...value,expected_version:now?.saved?.version ?? 0,matrix_id:data.matrix_id,request_id:crypto.randomUUID()};
    if (view.direct) {
      input.outcome=decision ?? decisionFor(input.comment);
      if ((comparison.rows[index].step.qualitative || state.temperature) && input.observation_mode!=='separate' &&
          !input.observation && input.result) {
        input.observation=input.result;
        input.observation_mode='result';
      }
      if (selection && decision) input.reviewed=true;
      if (state.reading?.source_token) input.source_token=state.reading.source_token;
    }
    return [input];
  });
  if(!rows.length || !edits.beginApply(snapshot,view.direct)) throw new Error('Check your edits before confirming current results.');
  const request=crypto.randomUUID();
  let backup:boolean|undefined;
  const finish=beginProgressChange(project,request);
  try {
    const receipt=await confirmExecution(project,{matrix_id:data.matrix_id,group_id:group,revision:data.revision,
      management_revision:data.management_revision,request_id:request,scope,review_token:review,confirmed_by:signer,
      mode:selection?'row':'group',rows});
    const expected=new Map(rows.map(row=>[rowKey(row),row]));
    const keys=new Set([...receipt.confirmed,...receipt.skipped].map(rowKey));
    if(receipt.project_id!==project || receipt.matrix_id!==data.matrix_id || receipt.request_id!==request ||
       keys.size!==rows.length || receipt.confirmed.length+receipt.skipped.length!==rows.length ||
       [...keys].some(key=>!expected.has(key)) || receipt.confirmed.some(row=>{
         const sent=expected.get(rowKey(row))!;
         return !row.decision || sent.outcome && row.decision.outcome!==sent.outcome || row.result!==sent.result || row.comment!==sent.comment ||
           ![sent.expected_version,sent.expected_version+1].includes(row.version);
       })) throw new Error('Check the original confirmation and reload the worksheet.');
    backup=receipt.snapshot_failed;
    if(receipt.confirmed.some(row=>row.version!==expected.get(rowKey(row))!.expected_version)){
      edits.acceptResults(receipt.confirmed);
      view.onEdit?.('changed');
      resultChanged(project);
    }
    return receipt;
  } finally { finish(); edits.finishApply(backup); }
}
