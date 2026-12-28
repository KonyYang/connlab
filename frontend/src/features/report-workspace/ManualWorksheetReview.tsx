import {useEffect,useRef,useState} from 'react';
import {previewWorksheetWrite,type WorksheetDraft,type WorksheetWritePlan} from '../../api/resultsWorksheet';
import {useInternalReport} from './reportContentMode';
import {ActionBar,ActionButton} from '../../components/common/Actions';
import type {useWorksheetAdoption} from './useWorksheetAdoption';
import {rowKey,sameText} from './worksheetReplies';
import type {Entry} from './worksheetEdits';
import './ManualWorksheetReview.css';

type Adoption=ReturnType<typeof useWorksheetAdoption>;
type Scope=NonNullable<Adoption['manual']>;
type Change=Parameters<Scope['replace']>[0];

export function ManualWorksheetReview({entry,adoption,disabled}:{
  entry?:Entry; adoption:Adoption; disabled:boolean;
}) {
  const row=entry?.saved;
  const scope=adoption.manual;
  if (disabled || !scope || !entry || !row?.manual_candidate || row.word_state!=='conflict' ||
      !row.decision || row.decision.outcome==='pending' || row.batch_id || entry.status || entry.needsRefresh ||
      !sameText(entry.value,row) || row.basis!==adoption.approval?.basis) return null;
  // Never move a comparison or an in-flight authorization to another row.
  return <Compare key={JSON.stringify([scope.token,rowKey(row),row.version])} row={row} scope={scope}/>;
}

function matches(row:WorksheetDraft, target:WorksheetWritePlan['targets'][number]) {
  return target.mode==='replace_manual' && rowKey(target)===rowKey(row) && target.version===row.version &&
    target.base_result===row.base_result && target.base_comment===row.base_comment &&
    target.result===row.result && target.comment===row.comment;
}

async function compare({project,matrix,token}:Scope,row:WorksheetDraft,signal:AbortSignal) {
  const input={matrix_id:matrix,token};
  const ordinary=await previewWorksheetWrite(project,input,signal);
  if (signal.aborted) return;
  const excluded=ordinary.excluded.filter(item=>rowKey(item)===rowKey(row));
  const key=excluded[0]?.manual_review;
  if (ordinary.token!==token || !ordinary.output_id || !Number.isSafeInteger(ordinary.revision) ||
      excluded.length!==1 || !key ||
      excluded[0].status!=='manual' || ordinary.targets.some(item=>rowKey(item)===rowKey(row))) return;
  const scoped=await previewWorksheetWrite(project,{...input,manual_review:key},signal);
  if (!scoped.plan_id || scoped.token!==token || scoped.output_id!==ordinary.output_id ||
      scoped.revision!==ordinary.revision || scoped.targets.length!==1 || !matches(row,scoped.targets[0])) return;
  return {manual_review:key,plan_id:scoped.plan_id,output_id:scoped.output_id,revision:scoped.revision};
}

function Compare({scope,row}:{scope:Scope;row:WorksheetDraft}) {
  const internal=useInternalReport();
  const [change,setChange]=useState<Change>();
  const [issue,setIssue]=useState('');
  const [busy,setBusy]=useState(false);
  const request=useRef<AbortController | undefined>(undefined);
  const panel=useRef<HTMLElement>(null);
  useEffect(()=>{
    if (!change) return;
    panel.current?.focus({preventScroll:true});
    panel.current?.scrollIntoView?.({block:'center'});
  },[change]);
  useEffect(()=>()=>request.current?.abort(),[]);
  async function review() {
    if (request.current) return;
    const controller=new AbortController();
    request.current=controller;
    setBusy(true);
    setIssue('');
    try {
      const next=await compare(scope,row,controller.signal);
      if (controller.signal.aborted) return;
      if (next) setChange(next);
      else setIssue((internal?'Report':'Word')+' change no longer matches this step. Recheck the report.');
    } catch (error) {
      if (!controller.signal.aborted) setIssue(error instanceof Error ? error.message : 'Could not compare this row.');
    } finally {
      if (!controller.signal.aborted) setBusy(false);
      request.current=undefined;
    }
  }
  return <section className="c6-manual" ref={panel} tabIndex={-1} aria-label={(internal?'Report':'Word')+' change · Step '+row.step_token}>
    {!change ? <ActionBar label={internal?'Manual report result':'Manual Word result'}>
      <span>Step {row.step_token} · Original {internal?'report':'Word'} text protected</span>
      <ActionButton size="compact" icon="columns" busy={busy} onClick={review}>Review {internal?'report':'Word'} change</ActionButton>
      {issue && <span role="alert">{issue}</span>}
    </ActionBar> : <>
      <strong>Step {row.step_token} · Only this row will change. The previous {internal?'report':'Word'} version is retained.</strong>
      <dl>
        <dt>Original {internal?'report':'Word'}</dt><dd>{row.base_result || '(blank)'}</dd><dd>{row.base_comment || '(blank)'}</dd>
        <dt>Proposed</dt><dd>{row.result}</dd><dd>{row.comment}</dd>
      </dl>
      <ActionBar label={internal?'Report replacement':'Word replacement'}>
        <ActionButton size="compact" variant="quiet" icon="close" onClick={()=>setChange(undefined)}>Keep original</ActionButton>
        <ActionButton size="compact" icon="save" onClick={()=>void scope.replace(change)}>Replace this {internal?'report':'Word'} row</ActionButton>
      </ActionBar>
    </>}
  </section>;
}
