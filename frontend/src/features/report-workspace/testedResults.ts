import {reviewProfessionalResult,type TestedSnapshot,type TestedRow,type ReviewOutcome,type ProfessionalReview} from '../../api/tested';
import {beginProgressChange,resultChanged} from '../../api/reportEvidenceChanges';
import type {TestGroup} from '../../api/client';
import type {WorksheetWord} from '../../api/resultsWorksheet';
import type {compareGroup} from './worksheetComparison';
import type {ConfirmTarget} from './worksheetConfirmations';
import type {Entry,WorksheetEdits} from './worksheetEdits';
import {rowKey,rowValues,sameText} from './worksheetReplies';
import type {QuickStatus} from './worksheetQuick';
import {readingMatches,temperatureByStep} from './worksheetCurrent';

export type Confirmation={
  edits:WorksheetEdits; word:WorksheetWord; projection:Map<string,Entry>;
  comparison:ReturnType<typeof compareGroup>; targets?:ConfirmTarget[];
  groups:Map<string,{targets?:ConfirmTarget[];comparison:ReturnType<typeof compareGroup>}>;
  signer:string; locked:boolean; flush?:(signal:AbortSignal)=>Promise<void>; onEdit?:(state:'changed')=>void;
};

const unavailable:QuickStatus={preview:false,confirmed:false,temperature:false};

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
    const currentReading=!!(reading?.source_token && !reading.issue);
    const preview=!!(ready && clean && !reading?.after_retest && !row?.skip_next && !row?.confirmation_issue && group && fact && group.status!=='on_hold' && group.status!=='stopped' &&
      !fact.reported_fail && !fact.verified_fail && !fact.pending && !fact.body_basis_review &&
      (temperature ? fact.linked && (!fact.evidence_review_required || currentReading) : !fact.linked) && reason!=='Duplicate step');
    const roundPending=!!fact?.retest_id;
    // A Tested response can flag an outstanding retest before Test Status
    // arrives. Do not promote an older standalone decision in that gap.
    const reviewCurrent=roundPending || !!fact?.retest_review ||
      !!(!fact && row?.confirmation_issue) ||
      !!(saved?.tested_confirmation && row && (!row.effective_tested || row.confirmation_issue));
    const confirmed=!!(clean && !entry?.status && signed && !reviewCurrent);
    state.set(key,{fact,reading,preview,roundPending,reviewCurrent,resultConflict:fact?.result_conflict,
      confirmed,temperature});
   });
  });
  return (key:string)=>state.get(key) ?? unavailable;
}

// Freeze the visible cells before draining the autosave queue. Never sign a
// replacement value arriving during the flush, even if it has a newer version.
export async function checkProfessionalResult(project:string,group:string,data:TestedSnapshot,view:Confirmation,
  status:(key:string)=>QuickStatus,signal:AbortSignal,selection:TestedRow,decision:ReviewOutcome) {
  const {edits,signer,targets,comparison}=view;
  const review=edits.data.review_token;
  const scope=data.scopes?.[group];
  if(!signer) throw new Error('Check the project leader before confirming current results.');
  if(!scope || !review || !targets?.length || data.management_revision==null || view.locked)
    throw new Error('Check the current worksheet and progress before confirming.');
  await view.flush?.(signal);
  signal.throwIfAborted();
  const snapshot=edits.snapshot;
  const key=rowKey(selection);
  const index=targets.findIndex(target=>target.key===key);
  const current=targets[index]?.current;
  const before=view.projection.get(key);
  const now=snapshot.get(key);
  if(!current || now?.status || !!before!==!!now || (now && !sameText(current,now.value)) ||
     (!before?.status && before?.saved?.version!==now?.saved?.version) || now?.needsRefresh)
    throw new Error('The worksheet changed. Review the current input before confirming.');
  const {reading,roundPending}=status(key);
  const step=comparison.rows[index].step;
  const temperature=readingMatches(current.result,reading) && decision==='pass' && current.comment==='Pass';
  const retest=step.qualitative && !step.metrics?.length && edits.data.retest_reviews?.some(row=>rowKey(row)===key);
  if (roundPending || (!temperature && !retest)) throw new Error('Recheck the measurement or completed retest in Details.');
  const input:ProfessionalReview['rows'][0]={...rowValues(current),expected_version:now?.saved?.version ?? 0,
    matrix_id:data.matrix_id,request_id:crypto.randomUUID(),reviewed:true,outcome:decision,
    ...(temperature?{source_token:reading!.source_token}:{})};
  if (input.observation_mode!=='separate' && !input.observation && input.result && decision!=='not_applicable') {
    input.observation=input.result;
    input.observation_mode='result';
  }
  if(!edits.beginApply(snapshot,true)) throw new Error('Check your edits before confirming current results.');
  const request=crypto.randomUUID();
  let backup:boolean|undefined;
  const finish=beginProgressChange(project,request);
  try {
    const receipt=await reviewProfessionalResult(project,{matrix_id:data.matrix_id,group_id:group,revision:data.revision,
      management_revision:data.management_revision,request_id:request,scope,review_token:review,confirmed_by:signer,
      mode:'row',rows:[input]});
    const [saved]=receipt.confirmed;
    if(receipt.project_id!==project || receipt.matrix_id!==data.matrix_id || receipt.request_id!==request ||
       receipt.confirmed.length+receipt.skipped.length!==1 || rowKey(saved ?? receipt.skipped[0])!==key ||
       saved && (saved.decision?.outcome!==input.outcome || saved.result!==input.result || saved.comment!==input.comment ||
         ![input.expected_version,input.expected_version+1].includes(saved.version)))
      throw new Error('Check the original review and reload the worksheet.');
    backup=receipt.snapshot_failed;
    if(saved && saved.version!==input.expected_version) {
      edits.acceptResults(receipt.confirmed);
      view.onEdit?.('changed');
      resultChanged(project);
    }
    return receipt;
  } finally { finish(); edits.finishApply(backup); }
}
