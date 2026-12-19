import {useLayoutEffect, useRef} from 'react';
import {ActionButton, IconButton} from '../../components/common/Actions';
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
  const input=useRef<HTMLInputElement>(null);
  const signed=items.filter(item=>item.signed).length;
  const normal=eligible(items);
  const all=signed===items.length;
  useLayoutEffect(()=>{if(input.current) input.current.indeterminate=!!signed && !all;});
  const title=all?'All confirmed · Select a row to withdraw individually':
    !normal.length?'No normal results eligible · Check the listed steps':
    !signer?'Set Project Leader to confirm results':
    'Confirm '+normal.length+' completed normal result'+(normal.length===1?'':'s')+' · '+signer;
  return <label className="c6-confirm" title={title}
    data-state={all?'complete':!normal.length?'review':disabled || !signer?'locked':'available'}>
    Confirm
    <input ref={input} type="checkbox" aria-label={'Confirm normal results for '+group}
      title={title} checked={all} disabled={disabled || !signer || !normal.length} onChange={()=>accept(normal)}/>
  </label>;
}

export function ReportCounts({counts}: {counts:Counts}) {
  return <span className="c6-countline" aria-label="Report progress">
    Report {counts.signed}/{counts.total} confirmed · {counts.written} written
    {counts.specialist>0 && ' · '+counts.specialist+' specialist not adopted'}
    {counts.pending>0 && ' · '+counts.pending+' unconfirmed'}
  </span>;
}

type Navigation={
  group:WorksheetGroup; groups:WorksheetGroup[]; progress:Progress; locked:boolean;
  go:(group:WorksheetGroup,index?:number)=>void;
};
export function GroupNavigation({group,groups,progress,locked,go}:Navigation) {
  const current=groups.indexOf(group);
  const previous=groups.slice(0,current).reverse().find(g=>g.rows.length);
  const next=groups.slice(current+1).find(g=>g.rows.length);
  const items=progress.groups.get(group.id)!;
  const more=groups.length>1;
  const label=/^group\s/i.test(group.label)?group.label:'Group '+group.label;
  const samples=group.rows[0]?.samples?.trim();
  const shared=samples && group.rows.every(row=>row.samples?.trim()===samples);
  const quantity=more && samples && /^\d+$/.test(samples) ? samples+(samples==='1'?' set':' sets') : samples;
  return <>
    {more?<div className="c6-switch">
      <IconButton label="Previous group" icon="arrow-left" disabled={locked || !previous}
        onClick={()=>previous && go(previous)}/>
      <div className="c6-group-picker">
        <select className="cl-select" aria-label="Current group" value={group.id} disabled={locked}
          onChange={e=>{const to=groups.find(g=>g.id===e.currentTarget.value);if(to)go(to);}}>
          {groups.map(g=>{
            const {counts,targets,hasFailure}=progress.groups.get(g.id)!;
            return <option key={g.id} value={g.id} disabled={!g.rows.length}>
              {g.label}{targets?' · '+counts.signed+'/'+counts.total:''}{hasFailure?' · Fail':''}
            </option>;
          })}
        </select>
        <span aria-hidden="true">{label}<UiIcon name="chevron-down"/></span>
      </div>
      <IconButton label="Next group" icon="arrow-right" disabled={locked || !next}
        onClick={()=>next && go(next)}/>
    </div>:<h3>{label}</h3>}
    {shared && <span title="Matrix samples">{!more && 'Samples '}{quantity}</span>}
    {items.targets ? <>
      <span><UiIcon name="check"/>{items.counts.signed}/{items.counts.total} confirmed</span>
      <span><UiIcon name="file"/>{items.counts.written} written{more && ' to Word'}</span>
    </>:<span>{group.rows.length} steps</span>}
  </>;
}

export function GroupExceptions({items,group,locate,locked}:{
  items:ConfirmTarget[];group:WorksheetGroup;locate:(index:number)=>void;locked:boolean
}) {
  const skipped=items.filter(item=>!item.signed && (!item.proposal || item.individual));
  const pending=skipped.filter(item=>item.reason==='Pending review');
  const first=skipped.find(item=>item.reason!=='Pending review');
  const count=eligible(items).length;
  const notes=new Map<string,number>();
  group.rows.forEach((row,i)=>{
    if (row.condition_review && !items[i].signed && !notes.has(row.condition_review)) notes.set(row.condition_review,i);
  });
  if (!skipped.length && !count && !notes.size) return null;
  return <div className={'c6-exceptions'+(skipped.length || notes.size?' risk':'')} role="status">
    <UiIcon name={skipped.length || notes.size?'warning':'list'}/>
    {skipped.length>0 && <details>
      <summary>{!count && !locked && 'No eligible rows · '}{skipped.length} to review
        {first && ' · Step '+first.token+' · '+(first.reason || 'Withdrawn')}
        {!!pending.length && ' · Pending · '+pending.slice(0,3).map(item=>'Step '+item.token).join(', ')}
        {pending.length>3 && ' +'+(pending.length-3)}
      </summary>
      {skipped.map((item,i)=><ActionButton key={i} icon="arrow-right" size="compact" variant="quiet"
        onClick={()=>locate(items.indexOf(item))}>Step {item.token} · {item.reason || 'Withdrawn'}</ActionButton>)}
    </details>}
    {Array.from(notes,([note,i])=><button key={note} type="button" onClick={()=>locate(i)}>
      Step {group.rows[i].token} · {note}
    </button>)}
    {count>0 && !locked && <span>Confirm {count} normal result{count===1?'':'s'} only after testing</span>}
  </div>;
}
