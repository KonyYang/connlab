import {useEffect,useMemo,useRef,useState} from 'react';
import type {ExecutionDetail,WorksheetPlan,WorksheetRow} from '../../api/resultsWorksheet';
import {ActionBar,ActionButton,IconButton} from '../../components/common/Actions';
import {rowKey,type Entry,type Row,type WorksheetEdits} from './worksheetEdits';
import {detailHasData,detailRemovalBlocker,newDetail,parseDetailRows,suggestedAdoption,withSavedReadings} from './executionDetails';
import {StepPanel} from './StepPanel';
import {copiedFields,stepNumber} from './reportStepPlan';

type Props={
  plan:WorksheetPlan;step:WorksheetRow;value:Row;edits:WorksheetEdits;entry?:Entry;anchor:HTMLElement;
  append:boolean;tested:boolean;blocked?:string;close:()=>void;removeDetailId?:string;
};
function sources(plan:WorksheetPlan,edits:WorksheetEdits,current:Row) {
  return plan.groups.flatMap(group=>group.rows.flatMap(step=>{
    const id=rowKey({group_id:group.id,row_id:step.row_id,step_token:step.token});
    const entry=edits.snapshot.get(id);
    const rows=entry?.saved?.execution_details;
    if (!rows?.length || id===rowKey(current) || entry?.status) return [];
    const groupName=/^group\b/i.test(group.label)?group.label:'Group '+group.label;
    return [{id,label:groupName+' · '+stepNumber(step)+' · '+step.test+' ('+rows.length+')',rows}];
  }));
}

export function ExecutionStructure({plan,step,value,edits,entry,anchor,append,tested,blocked,close,removeDetailId}:Props) {
  const saved=entry?.saved?.execution_details;
  const original=!saved?.length?edits.data.detail_originals?.find(item=>rowKey(item)===rowKey(value)):undefined;
  const prior=entry?.detailWrite?.execution_details ?? saved ?? [];
  const [base,rebase]=useState(entry?.saved);
  const [priorInput]=useState(entry?.detailWrite);
  const needsTarget=!saved?.length && (original?original.has_draft:!!(value.result || value.comment || value.observation || tested));
  const [removal]=useState(()=>{
    if (!removeDetailId) return;
    const index=prior.findIndex(row=>row.detail_id===removeDetailId);
    const row=prior[index];
    if (!row || detailRemovalBlocker(row,!!base?.detail_origin && prior.length===1)) return;
    return {row,label:stepNumber(step)+'-'+(index+1)+' · '+row.test};
  });
  const [rows,set]=useState<ExecutionDetail[]>(()=>{
    if (removal) return prior.filter(row=>row!==removal.row);
    return prior.length?[...prior,...(append?[newDetail()]:[])]:[newDetail()];
  });
  const keepLast=!!entry?.saved?.detail_origin && rows.length<=1;
  const [record,expand]=useState(!!(entry?.detailWrite?.expand_record ?? entry?.saved?.expand_record));
  const [adoption,adopt]=useState(entry?.detailWrite?.adopt_into);
  const [originalId,assignOriginal]=useState(entry?.detailWrite?.original_into ?? '');
  const [mode,show]=useState<'copy'|'paste'>();
  const [text,paste]=useState('');
  const [error,report]=useState('');
  const [copyNote,notify]=useState('');
  function copy(row:ExecutionDetail) {
    const {fields,omitted}=copiedFields(row);
    if (omitted.length) notify('Old chart or table references were left out. Review the blank fields before applying.');
    return newDetail(fields);
  }
  const [source,pick]=useState('');
  const [submitted,wait]=useState(false);
  const [selected,focus]=useState(append?rows.length-1:0);
  const list=useRef<HTMLDivElement>(null);
  const choices=useMemo(()=>sources(plan,edits,value),[plan,edits,value]);
  const chosen=choices.find(item=>item.id===source);
  const target=adoption && rows.some(d=>d.detail_id===adoption)?adoption:original?'':suggestedAdoption(step,rows);
  const originalTarget=original?.same_draft && needsTarget?target:originalId;
  const invalidOriginal=original && (!rows.some(d=>d.detail_id===originalTarget) ||
    needsTarget && !original.same_draft && originalTarget===target);
  const saving=entry?.status==='saving' || entry?.status==='pending';
  const stale=(entry?.saved?.version ?? 0)!==(base?.version ?? 0);
  const conflict=entry?.status==='conflict' && !!entry.latest;
  const latest=conflict?entry.latest:stale?entry?.saved:undefined;
  const combined=latest && base && !submitted && !saving && !blocked && !edits.matrixMoved &&
    !entry?.detachedDetail && withSavedReadings(base,rows,latest);
  function useSaved() {
    if (!latest || !combined) return;
    if (conflict) edits.discard(rowKey(value));
    set(combined);rebase(latest);report('');
  }
  const missingTarget=!!removeDetailId && !removal;
  const issue=blocked || (missingTarget?'This detail changed. Reopen the step to review its results.':
    combined?'Another window saved results. Keep those results with your new rows, then apply.':
    stale?'The parent step changed. Reopen the details before applying.':
    conflict?'Another change was saved first. Compare the saved details on the step.':entry?.message);
  useEffect(()=>{
    if (!submitted || saving) return;
    if (!entry?.status && stale) close();
    else wait(false);
  },[submitted,saving,entry,stale,close]);
  useEffect(()=>{
    list.current?.querySelectorAll<HTMLTextAreaElement>('textarea[data-test]')[selected]?.focus();
  },[selected,rows.length]);
  function appendRows(next:ExecutionDetail[],replaceBlank=true) {
    const last=rows.at(-1);
    const empty=replaceBlank && last && !detailHasData(last) &&
      ![last.test,last.description,last.condition,last.requirement,last.method,last.samples].some(Boolean);
    const base=empty?rows.slice(0,-1):rows;
    set([...base,...next]);
    focus(base.length);
    report('');show(undefined);paste('');
  }
  function pasteRows(data:string) {
    try {appendRows(parseDetailRows(data));}
    catch(cause) {show('paste');paste(data);report((cause as Error).message);}
  }
  function move(index:number,offset:number) {
    const next=[...rows];
    next.splice(index+offset,0,...next.splice(index,1));
    set(next);focus(index+offset);
  }
  function field(row:ExecutionDetail,i:number,key:'test'|'description'|'requirement'|'condition'|'method'|'samples',label:string) {
    return <label>{label}<textarea data-test={key==='test'?'':undefined} rows={1} aria-label={token(i)+' '+label}
      value={row[key] ?? ''} required={key==='test'}
      onPaste={event=>{
        const clipboard=event.clipboardData.getData('text');
        if (key==='test' && /[\n\t]/.test(clipboard.trimEnd())) {
          event.preventDefault();pasteRows(clipboard);
        }
      }}
      onChange={event=>set(rows.map(item=>item===row?{...row,[key]:event.target.value}:item))}/></label>;
  }
  function apply() {
    report('');
    if (edits.changeDetails(value,plan.revision,rows,{apply:true,expand_record:record,
        ...(original && {original_into:originalTarget,original_result:original.result,original_comment:original.comment,
          original_condition:original.condition}),
        adopt_into:needsTarget?target:undefined,expected_done:needsTarget?!!tested:undefined}))
      wait(true);
    else report('Finish saving this step and try again. Your entries are still here.');
  }
  const token=(i:number)=>stepNumber(step)+'-'+(i+1);
  const title=removal?'Remove execution detail '+removal.label:
    (append?'Add substep '+token(prior.length):'Edit substeps')+' · Step '+stepNumber(step)+' · '+step.test;
  function cancel() {
    if (!priorInput && entry?.detailWrite && !entry.latest && !entry.uncertainWrite &&
        (entry.status==='rejected' || entry.status==='conflict')) edits.discard(rowKey(value));
    close();
  }
  return <StepPanel anchor={anchor} title={title} close={cancel} wide busy={submitted}>
    <fieldset className="rs-form" disabled={submitted}>
      <small>Chapter 6 only · Matrix and Chapters 4–5 keep Step {stepNumber(step)}.</small>
      {!removeDetailId && <>
      <div className="rs-structure" ref={list}>
        {rows.map((row,i)=><div className="rs-detail" key={row.detail_id}>
          <strong>{token(i)}</strong>
          {field(row,i,'test','Test')}{field(row,i,'requirement','Requirement')}
          {field(row,i,'description','Step Description')}
          <div className="rs-row-actions">
            <IconButton icon="arrow-up" label={'Move '+token(i)+' up'} disabled={i===0} onClick={()=>move(i,-1)}/>
            <IconButton icon="arrow-down" label={'Move '+token(i)+' down'} disabled={i===rows.length-1} onClick={()=>move(i,1)}/>
            <IconButton icon="copy" label={'Duplicate '+token(i)+' structure'} onClick={()=>{
              const next=[...rows];next.splice(i+1,0,copy(row));set(next);focus(i+1);
            }}/>
            <IconButton icon="close" label={'Remove detail '+token(i)}
              title={detailRemovalBlocker(row,keepLast) || 'Remove empty detail'}
              disabled={!!detailRemovalBlocker(row,keepLast)} onClick={()=>set(rows.filter(item=>item!==row))}/>
          </div>
          <details className="rs-detail-method"><summary>Details{[row.method,row.condition,row.samples].filter(Boolean)
            .map((item,index)=><span key={index}> · {item}</span>)}</summary>
            <div className="rs-fields">{field(row,i,'method','Method')}{field(row,i,'condition','Condition')}
              {field(row,i,'samples','Sample allocation')}</div></details>
        </div>)}
      </div>
      <ActionBar label="Detail structure">
        <ActionButton icon="plus" size="compact" onClick={()=>appendRows([newDetail()],false)}>Add detail</ActionButton>
        <ActionButton icon="sheet" size="compact" aria-expanded={mode==='paste'} onClick={()=>show(mode==='paste'?undefined:'paste')}>Paste rows</ActionButton>
        {!!choices.length && <ActionButton icon="copy" size="compact" aria-expanded={mode==='copy'}
          onClick={()=>show(mode==='copy'?undefined:'copy')}>Copy from step…</ActionButton>}
      </ActionBar>
      {mode==='paste' && <div className="rs-line">
        <label className="rs-stretch">Excel rows · Test, Requirement, Step Description, Condition
          <textarea autoFocus rows={2} value={text} onChange={e=>paste(e.target.value)}/></label>
        <ActionButton size="compact" disabled={!text.trim()} onClick={()=>pasteRows(text)}>Add rows</ActionButton></div>}
      {mode==='copy' && <div className="rs-line">
        <label>Copy structure only<select value={source} onChange={e=>pick(e.target.value)}>
          <option value="">Choose a step</option>
          {choices.map(item=><option key={item.id} value={item.id}>{item.label}</option>)}
        </select></label>
        <ActionButton size="compact" disabled={!chosen} onClick={()=>chosen && appendRows(chosen.rows.map(copy))}>Copy details</ActionButton>
      </div>}
      {needsTarget && <div className="rs-adopt">
        {original && <strong>{original.same_draft?'Report and worksheet':'Worksheet draft'}</strong>}
        <span>{[value.result || value.observation,value.comment,tested?'Done':''].filter(Boolean).join(' · ')}</span>
        <label>Keep existing result in<select value={target} onChange={e=>adopt(e.target.value)}>
          <option value="">Choose a detail</option>{rows.map((row,i)=><option key={row.detail_id} value={row.detail_id}>
            {token(i)} · {row.test}</option>)}</select></label>
      </div>}
      {original && !(needsTarget && original.same_draft) && <div className="rs-adopt">
        <strong>Original report</strong><span>{[original.result,original.comment].filter(Boolean).join(' · ')}</span>
        <label>Keep original report text in<select value={originalTarget} onChange={e=>assignOriginal(e.target.value)}>
          <option value="">Choose a detail</option>{rows.map((row,i)=><option key={row.detail_id} value={row.detail_id}
            disabled={needsTarget && row.detail_id===target}>{token(i)} · {row.test}</option>)}</select></label>
      </div>}
      {original && original.condition!==original.plan_condition && <div className="rs-impact" role="note">
        <strong>Review the test conditions</strong><div>Report · {original.condition}</div>
        <div>Matrix · {original.plan_condition}</div></div>}
      {!!rows.length && <label className="rs-option"><input type="checkbox" checked={record}
        onChange={e=>expand(e.target.checked)}/>Expand in Test Record</label>}
      </>}
      {keepLast?<small>Keep one detail for the original report result. Edit it to correct the entry.</small>:
        !rows.length && !!prior.length && <small>Apply to restore an ordinary step.</small>}
      {copyNote && <small role="status">{copyNote}</small>}
      {(error || issue) && <div role="alert" className="rs-error">{error || issue}</div>}
      <ActionBar label="Execution detail actions">
        {combined && <ActionButton size="compact" icon="refresh" onClick={useSaved}>Keep new rows and saved results</ActionButton>}
        <ActionButton size="compact" variant={removal?'risk':'primary'} busy={submitted}
          disabled={missingTarget || !!blocked || !!saving || stale || conflict || !!invalidOriginal || !rows.length && (!prior.length || keepLast) ||
            rows.some(row=>!row.test.trim()) || needsTarget && !target || !!(mode==='paste' && text.trim())} onClick={apply}>Apply</ActionButton>
        <ActionButton size="compact" variant="quiet" autoFocus={!!removal} onClick={cancel}>Cancel</ActionButton>
      </ActionBar>
    </fieldset>
  </StepPanel>;
}
