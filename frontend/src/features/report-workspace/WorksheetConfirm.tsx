import {scopeReason,useInternalReport} from './reportContentMode';
import {ActionButton, IconButton} from '../../components/common/Actions';
import {useTestedGroups,useHeldResults,useExecutionNotice,useCurrentExecutionMode} from './TestedProgress';
import {UiIcon} from '../../components/common/UiIcon';
import type {WorksheetGroup} from '../../api/resultsWorksheet';
import type {ConfirmTarget} from './worksheetConfirmations';
import type {Row} from './worksheetEdits';
import type {Counts,worksheetProgress} from './worksheetProgress';

type Progress=ReturnType<typeof worksheetProgress>;
type Props={
  group:string; items:ConfirmTarget[]; disabled:boolean; signer:string;
  accept:(rows:Row[])=>void;
};

export function eligible(items:ConfirmTarget[]) {
  return items.flatMap(item=>item.proposal && !item.individual?[item.proposal]:[]);
}

export function WorksheetConfirm({group,items,disabled,signer,accept}:Props) {
  const normal=eligible(items);
  if(!normal.length) return null;
  const title=signer?'Confirm only completed normal results · '+signer:'Set Project Leader to confirm results';
  return <ActionButton size="compact" icon="check" title={title} aria-label={'Confirm normal results for '+group}
    disabled={disabled || !signer} onClick={()=>accept(normal)}>
    Confirm {normal.length} normal result{normal.length===1?'':'s'}
  </ActionButton>;
}

export function ReportCounts({counts,full,reported=0,basis=0}: {counts:Counts;full?:boolean;reported?:number;basis?:number}) {
  const internal=useInternalReport();
  const held=useHeldResults()?.size ?? 0;
  const notice=useExecutionNotice();
  if (useCurrentExecutionMode()) return null;
  const line=<span className="c6-countline" aria-label="Report progress">
    Report {notice?'· '+notice:<>{counts.signed-held}/{counts.total} confirmed</>} · {counts.written} {internal?'saved':'written'}
    {counts.specialist>0 && ' · '+counts.specialist+' specialist not adopted'}
    {!notice && counts.pending+held>0 && ' · '+(counts.pending+held)+' unconfirmed'}
    {reported>0 && ' · '+reported+(internal?' reported failures in the report':' reported failures in Word')}
    {basis>0 && ' · '+basis+' to review against Chapter 5'}
  </span>;
  return full ? <details className="c6-report-counts"><summary>Report progress</summary>{line}</details> : line;
}

type Navigation={
  group:WorksheetGroup; groups:WorksheetGroup[]; progress:Progress; locked:boolean;
  go:(group:WorksheetGroup,index?:number)=>void;
};
export function GroupNavigation({group,groups,progress,locked,go}:Navigation) {
  const internal=useInternalReport();
  const testedGroups=useTestedGroups();
  const currentExecution=useCurrentExecutionMode();
  const current=groups.indexOf(group);
  const previous=groups.slice(0,current).reverse().find(g=>g.rows.length);
  const next=groups.slice(current+1).find(g=>g.rows.length);
  const items=progress.groups.get(group.id)!;
  const heldRows=useHeldResults();
  const held=items.targets?.filter(item=>heldRows?.has(item.key)).length ?? 0;
  const more=groups.length>1;
  const label=/^group\s/i.test(group.label)?group.label:'Group '+group.label;
  const samples=group.rows[0]?.samples?.trim();
  const shared=samples && group.rows.every(row=>row.samples?.trim()===samples);
  const numeric=samples && /^\d+$/.test(samples);
  const quantity=numeric && internal ? samples+(samples==='1'?' sample':' samples') :
    numeric && more ? samples+(samples==='1'?' set':' sets') : samples;
  return <>
    {more?<div className="c6-switch">
      <IconButton label="Previous group" icon="arrow-left" disabled={locked || !previous}
        onClick={()=>previous && go(previous)}/>
      <div className="c6-group-picker">
        <select className="cl-select" aria-label="Current group" value={group.id} disabled={locked}
          onChange={e=>{const to=groups.find(g=>g.id===e.currentTarget.value);if(to)go(to);}}>
          {groups.map(g=>{
            const summary=testedGroups?.get(g.id);
            return <option key={g.id} value={g.id} disabled={!g.rows.length}>
              {g.label}{summary && (summary.total?' · '+summary.tested+'/'+summary.total+(currentExecution?' done':' tested'):' · Not applicable')}
              {summary?.na?' · '+summary.na+' N/A':''}
              {summary?.incomplete?' · '+summary.incomplete+' incomplete':''}
              {summary?.conflicts.length?' · Check execution':''}
              {summary?.managed && ' · '+summary.managed}
              {summary?.retests.some(({step})=>step.retest_id) && ' · Retest required'}
              {summary?.retests.some(({step})=>step.retest_review) && ' · Review after retest'}
              {summary?.legacy && progress.groups.get(g.id)?.hasFailure?' · Fail':''}
              {summary && Object.values(summary.issues).filter(Boolean).map(text=>' · '+text).join('')}
            </option>;
          })}
        </select>
        <span aria-hidden="true">{label}<UiIcon name="chevron-down"/></span>
      </div>
      <IconButton label="Next group" icon="arrow-right" disabled={locked || !next}
        onClick={()=>next && go(next)}/>
    </div>:<h3>{label}</h3>}
    {shared && <span title="Matrix samples">{(internal ? !numeric : !more) && 'Samples '}{quantity}</span>}
    {!internal && (items.targets ? <>
      <span><UiIcon name="check"/>{items.counts.signed-held}/{items.counts.total} confirmed</span>
      <span><UiIcon name="file"/>{items.counts.written} {internal?'saved in report':more?'written to Word':'written'}</span>
    </>:<span>{group.rows.length} steps</span>)}
  </>;
}

export function GroupExceptions({items,group,locate,locked}:{
  items:ConfirmTarget[];group:WorksheetGroup;locate:(index:number)=>void;locked:boolean
}) {
  const internal=useInternalReport();
  const skipped=items.filter(item=>!item.signed && (!item.proposal || item.individual));
  const pending=skipped.filter(item=>item.reason==='Pending review');
  const first=skipped.find(item=>item.reason!=='Pending review');
  const count=eligible(items).length;
  const notes=new Map<string,number>();
  group.rows.forEach((row,i)=>{
    if (row.condition_review && !items[i].signed && !notes.has(row.condition_review)) notes.set(row.condition_review,i);
  });
  if (!skipped.length && !notes.size) return null;
  return <div className={'c6-exceptions'+(notes.size?' risk':'')} role="status">
    <UiIcon name={notes.size?'warning':'list'}/>
    {skipped.length>0 && <details>
      <summary>{!count && !locked && 'Engineering review · '}{skipped.length} to review
        {first && ' · Step '+first.token+' · '+scopeReason(first.reason || 'Withdrawn',internal)}
        {!!pending.length && ' · Pending · '+pending.slice(0,3).map(item=>'Step '+item.token).join(', ')}
        {pending.length>3 && ' +'+(pending.length-3)}
      </summary>
      {skipped.map((item,i)=><ActionButton key={i} icon="arrow-right" size="compact" variant="quiet"
        onClick={()=>locate(items.indexOf(item))}>Step {item.token} · {scopeReason(item.reason || 'Withdrawn',internal)}</ActionButton>)}
    </details>}
    {Array.from(notes,([note,i])=><button key={note} type="button" onClick={()=>locate(i)}>
      Step {group.rows[i].token} · {note}
    </button>)}
  </div>;
}
