import {useLayoutEffect, useRef} from 'react';
import {ActionButton} from '../../components/common/Actions';
import {WorksheetLeader, type useWorksheetLeader} from './WorksheetLeader';
import type {ConfirmTarget} from './worksheetConfirmations';
import type {Row} from './worksheetEdits';

type Props={
  group:string; items:ConfirmTarget[]; disabled:boolean; leader:ReturnType<typeof useWorksheetLeader>;
  accept:(rows:Row[])=>void; locate:(index:number)=>void;
};

export function WorksheetConfirm({group,items,disabled,leader,accept,locate}:Props) {
  const input=useRef<HTMLInputElement>(null);
  const signed=items.filter(item=>item.signed).length;
  const normal=items.flatMap(item=>item.proposal && !item.individual?[item.proposal]:[]);
  const skipped=items.filter(item=>!item.signed && (!item.proposal || item.individual));
  const all=signed===items.length;
  useLayoutEffect(()=>{if(input.current) input.current.indeterminate=!!signed && !all;},[signed,all]);
  return <div className="c6-confirm">
    <label title="Confirm the displayed Pass results after completing the assigned tests and sample checks">
      <input ref={input} type="checkbox" aria-label={'Confirm normal results for '+group}
        checked={all} disabled={disabled || !leader.signer || !normal.length} onChange={()=>accept(normal)}/>
      {normal.length>0 && <span>Confirm {normal.length} normal</span>}
    </label>
    <span>{signed}/{items.length} confirmed</span>
    {!!skipped.length && <details>
      <summary>{skipped.length} excluded</summary>
      {skipped.map((item,i)=><ActionButton key={i} icon="edit" size="compact" variant="quiet"
        onClick={()=>locate(items.indexOf(item))}>Step {item.token} · {item.reason || 'Withdrawn'}</ActionButton>)}
    </details>}
    {!leader.signer && <WorksheetLeader leader={leader} locked={disabled}/>}
    {normal.length>0 && <span className="c6-attest">Confirm only completed tests and checked samples{leader.signer?' · '+leader.signer:''}</span>}
  </div>;
}
