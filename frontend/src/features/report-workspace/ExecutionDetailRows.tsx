import {stepNumber} from './reportStepPlan';
import {useTestedStep} from './TestedProgress';
import {Fragment,useState,useLayoutEffect,useRef,type ReactNode} from 'react';
import type {ExecutionDetail,WorksheetRow} from '../../api/resultsWorksheet';
import {ActionButton,IconButton} from '../../components/common/Actions';
import {UiIcon} from '../../components/common/UiIcon';
import {ExecutionDetailReview} from './ExecutionDetailReview';
import {HistoricalDecision} from './HistoricalDecision';
import {detailRemovalBlocker,mergeDetailInput} from './executionDetails';
import {CellInput} from './WorksheetInput';
import {PlanActions,StepControls,useStepMenu,type StepActions} from './WorksheetStepActions';
import {rowKey,type Entry,type Row,type WorksheetEdits} from './worksheetEdits';
import {resultTemplates} from './worksheetResultTemplates';
import {isExclusionMarker} from './worksheetReplies';

type Props={
  index:number;headers:string[];entry:Entry;edits:WorksheetEdits;revision:number;
  value:Row;step:WorksheetRow;selected:boolean;full:boolean;locked:boolean;select:()=>void;
  open?:StepActions;openData?:()=>void;sources?:()=>ReactNode;initialPanel?:'details'|'sources';
};

function CompareDetails({entry,edits,step}:{entry:Entry;edits:WorksheetEdits;step:WorksheetRow}) {
  const key=rowKey(entry.value);
  const {latest,saved,detailWrite,message}=entry;
  if (!detailWrite) return null;
  const canMerge=latest && saved && saved.version<latest.version && !!mergeDetailInput(saved.execution_details ?? [],
    detailWrite.execution_details,latest.execution_details ?? []);
  return <div role="alert" className="rs-error">
    <strong>{message || 'These details were not saved.'}</strong>
    {latest && <div>
      Saved in another window
      {latest.execution_details?.length?latest.execution_details.map((row,i)=><div key={row.detail_id}>
        {[(latest.step_token===step.token?stepNumber(step):latest.step_token)+'-'+(i+1),row.test,row.method,row.condition,row.requirement,row.samples,row.result,row.comment,row.done?'Done':'',
          row.exclusion_reason,row.customer_exemption,...(row.references ?? []).map(r=>[r.label,r.section].filter(Boolean).join(' '))]
          .filter(Boolean).join(' · ')}</div>):' · '+[latest.result,latest.comment].filter(Boolean).join(' · ')}
    </div>}
    {edits.detailsBlocked && <div>{edits.detailsBlocked}</div>}
    {!latest && !edits.detailsBlocked && <ActionButton size="compact" icon="refresh" onClick={()=>edits.retry(key)}>Retry details</ActionButton>}
    {canMerge && !edits.detailsBlocked && <ActionButton size="compact" onClick={()=>edits.keepDetailChanges(key)}>Keep my changes</ActionButton>}
    <ActionButton size="compact" variant="quiet" onClick={()=>edits.discard(key)}>{latest?'Use saved details':'Discard unsaved details'}</ActionButton>
  </div>;
}

export function RetainedDetails({entry,edits}:{entry:Entry;edits:WorksheetEdits}) {
  const request=entry.detailWrite!;
  return <div role="alert" className="rs-error">
    <strong>Unsent details from a different plan · Step {request.step_token}</strong>
    <p>The Matrix changed. Copy any information you need before discarding this local input.</p>
    <textarea readOnly rows={3} aria-label="Unsent details" value={request.execution_details.map((d,i)=>
      [request.step_token+'-'+(i+1),d.test,d.method,d.requirement,d.description,d.condition,d.samples,d.result,d.comment,
        d.done?'Done':'',d.exclusion_reason,d.customer_exemption,
        ...d.references?.map(r=>[r.label,r.section].filter(Boolean).join(' ')) ?? []].join('\t')).join('\n')}/>
    <ActionButton size="compact" variant="quiet" onClick={()=>edits.discard(rowKey(entry.value))}>Discard unsent details</ActionButton>
  </div>;
}

function cellChange(row:ExecutionDetail,field:'result'|'comment',text:string,chosen:boolean):Partial<ExecutionDetail> {
  if (field==='comment') return {comment:text,auto_comment:false,...(chosen && {done:true}),
    ...(chosen && text==='Pass' && !row.result && row.normal_result && {result:row.normal_result})};
  const suggest=chosen && (!row.comment || row.auto_comment) && text===row.normal_result;
  return {result:text,...(chosen && {done:true}),...(suggest?{comment:'Pass',auto_comment:true}:
    row.auto_comment?{comment:'',auto_comment:true}:{})};
}

function Summary({entry,rows,step,review}:{
  entry:Entry;rows:ExecutionDetail[];step:WorksheetRow;review:(row:ExecutionDetail)=>void;
}) {
  const summary=entry.saved?.detail_summary;
  const first=rows.findIndex(row=>row.issue || row.outcome==='review');
  const index=first>=0?first:rows.findIndex(row=>row.outcome==='fail');
  const finished=summary?.finished ?? rows.filter(d=>!d.exclusion_reason && d.done &&
    d.outcome && ['pass','acceptable','fail','refer'].includes(d.outcome)).length;
  const applicable=summary?.applicable ?? rows.filter(d=>!d.exclusion_reason).length;
  const failed=summary?.failed ?? rows.filter(d=>!d.exclusion_reason && d.outcome==='fail').length;
  const references=summary?.references ?? rows.filter(d=>!d.exclusion_reason && d.outcome==='refer').length;
  return <div className="rs-summary">
    <span>{applicable?finished+'/'+applicable+' complete':'Review N/A'}</span>
    {rows.length>applicable && <small>{rows.length-applicable} N/A</small>}
    {failed>0 && <strong className="rs-fail">{failed} Fail</strong>}
    {references>0 && <span>{references} {references===1?'reference':'references'}</span>}
    {finished<applicable && <span>Pending</span>}
    {index>=0 && <button type="button" className="c6-step-open c6-direct-problem" onClick={()=>review(rows[index])}>
      Check {stepNumber(step)}-{index+1}</button>}
  </div>;
}

export function ExecutionDetailRows({index,headers,entry,edits,revision,value,step,selected,full,locked,select,open,openData,sources,initialPanel}:Props) {
  const popup=useStepMenu();
  const [expanded,expand]=useState(true);
  const [menu,toggle]=useState(!!initialPanel);
  const [viewSources,view]=useState(initialPanel==='sources');
  const {status:{fact}}=useTestedStep(rowKey(value));
  const panel=useRef<HTMLDivElement>(null);
  useLayoutEffect(()=>{
    if (!panel.current) return;
    panel.current.focus({preventScroll:true});
    panel.current.scrollIntoView?.({block:'nearest'});
  },[menu]);
  const [active,show]=useState<{id:string;exclude?:boolean}>();
  const rows=entry.detailWrite?.execution_details ?? entry.saved?.execution_details ?? [];
  const directSource=useRef(initialPanel==='sources');
  const missing=entry.status ? undefined : fact?.missing_records;
  useLayoutEffect(()=>{
    if (!directSource.current || !menu || !missing) return;
    directSource.current=false;
    const id=missing.length===1 && missing[0].detail_id;
    if (id && rows.some(row=>row.detail_id===id)) show({id});
  },[menu,missing,rows]);
  const problem=entry.status==='failed' || entry.status==='conflict' || entry.status==='rejected';
  const attention=rows.some(row=>!!row.issue || row.outcome==='review' || row.outcome==='fail');
  const width=full?7:6;
  function review(row:ExecutionDetail,exclude=false) {
    expand(true);show({id:row.detail_id,exclude});
  }
  return <>
    <tr data-step-row="" data-step-index={index} className={'rs-parent'+(selected?' is-target':'')}
      data-attention={attention || undefined} onFocus={select} onClick={select} onContextMenu={popup.contextMenu}>
      <td data-label={headers[0]}>
        <span className="rs-step">
          {open?<StepControls popup={popup} open={open} token={stepNumber(step)}/>:stepNumber(step)}</span>
        <button type="button" className="c6-step-open" aria-label={'Details for step '+stepNumber(step)}
          aria-expanded={menu} onClick={()=>toggle(!menu)}>Details</button>
      </td>
      <td data-label={headers[1]} colSpan={full?3:2}>
        <button type="button" className="rs-parent-test" aria-expanded={expanded}
          aria-label={(expanded?'Collapse':'Expand')+' step '+stepNumber(step)+' execution details'} onClick={()=>expand(!expanded)}>
          <UiIcon name={expanded?'chevron-down':'arrow-right'}/><strong>{step.test}</strong>
        </button>
        {step.condition && <span className="c6-step-condition">{step.condition}</span>}
      </td>
      <td data-result="" colSpan={3} tabIndex={-1}>
        <Summary {...{entry,rows,step,review}}/>
      </td>
    </tr>
    {problem && <tr className="c6-detail-row"><td colSpan={width}><CompareDetails {...{entry,edits,step}}/></td></tr>}
    {menu && <tr className="c6-detail-row"><td colSpan={width}>
      <div ref={panel} tabIndex={-1} role="region" aria-label={'Step '+stepNumber(step)+' · '+step.test}
        onKeyDown={event=>{if (event.key==='Escape' && event.currentTarget===event.target) {
          toggle(false);
          event.currentTarget.closest('tr')?.previousElementSibling?.querySelector<HTMLButtonElement>('.c6-step-open')?.focus();
        }}}>
        {open && <PlanActions open={open} details/>}
        <HistoricalDecision record={entry.saved?.historical_decision}/>
        {fact?.reasons?.map(reason=><div key={reason} className="c6-warning">{reason}</div>)}
        {missing?.map(record=>{
          const i=rows.findIndex(row=>row.detail_id===record.detail_id);
          if (i<0) return null;
          return <div className="c6-missing" key={record.detail_id}>Original test data missing · {record.label} · {rows[i].description}
            {' · '}{active?.id===record.detail_id ? 'Step '+stepNumber(step)+'-'+(i+1) :
              <button type="button" className="report-editor-link" onClick={()=>review(rows[i])}>
                Review sources for {stepNumber(step)}-{i+1}</button>}</div>;
        })}
        {!!missing?.length && openData && <ActionButton size="compact" icon="folder" onClick={openData}>
          Import data or reference a report</ActionButton>}
        {sources && fact?.linked && <>
          <button type="button" className="c6-step-open" aria-expanded={viewSources} onClick={()=>view(!viewSources)}>
            {viewSources?'Hide result sources':'View result sources'}</button>
          {viewSources && sources()}
        </>}
      </div>
    </td></tr>}
    {expanded && rows.map((row,i)=>{
      const token=stepNumber(step)+'-'+(i+1);
      const removalBlocked=open?.detailsBlocked || detailRemovalBlocker(row,!!entry.saved?.detail_origin && rows.length===1);
      const visible=active?.id===row.detail_id;
      const excluded=!!row.exclusion_reason;
      const issue=excluded?'':isExclusionMarker(row.comment)?'Add a reason to confirm N/A.':row.issue;
      const change=(patch:Partial<ExecutionDetail>)=>{
        const {detail_id}=row;
        const current=edits.snapshot.get(rowKey(value));
        const base=current?.detailWrite?.execution_details ?? current?.saved?.execution_details;
        if (!base?.some(item=>item.detail_id===detail_id) || locked) return;
        edits.changeDetails(value,revision,base.map(item=>item.detail_id===detail_id?{...item,...patch}:item));
      };
      function input(field:'result'|'comment') {
        const result=field==='result';
        const detail={token,change:(key:'result'|'comment',text:string,chosen:boolean)=>change(cellChange(row,key,text,chosen))};
        return <td data-label={headers[result?4:5]} data-column={field} className="c6-entry">
          <CellInput field={field} value={{...value,result:row.result,comment:row.comment}} edits={edits}
            detail={detail} excluded={excluded} locked={locked || excluded}
            hint={result?row.normal_result || 'Enter result':'Pending'} wordings={result && row.normal_result?[row.normal_result]:undefined}
            templates={result?resultTemplates(row.result_templates):undefined}
            onExclude={()=>review(row,true)}/>
          {result && !excluded && row.references?.map((link,j)=><button type="button" key={link.kind+link.id+j}
            className="c6-step-open rs-reference" onClick={()=>review(row)}>
            {link.label}{link.section?' · '+link.section:''}</button>)}
          {result && issue && <div className="c6-direct-problem c6-difference">
            <span>{issue}</span>{!visible && <button type="button" className="c6-step-open"
              aria-label={'Review step '+token} onClick={()=>review(row)}>Review step</button>}
          </div>}
        </td>;
      }
      return <Fragment key={row.detail_id}>
        <tr className="rs-child" data-outcome={excluded?undefined:row.outcome==='fail'?'Fail':row.outcome==='pass'?'Pass':undefined}
          data-conflict={!!issue || undefined} onFocus={select} onClick={select}>
          <td data-label={headers[0]}>
            <span className="rs-step">{token}
              {open && <IconButton icon="trash" className="rs-remove" variant="quiet" label={'Remove execution detail '+token}
                disabled={locked || !!removalBlocked} title={removalBlocked || 'Remove detail '+token+' from Chapter 6'}
                onClick={event=>open.launch('structure',event.currentTarget,{removeDetailId:row.detail_id})}/>}
            </span>
            <button type="button" className="c6-step-open" aria-label={'Details for step '+token} aria-expanded={visible}
              onClick={()=>visible?show(undefined):review(row)}>Details</button></td>
          <td data-label={headers[1]}><strong>{row.test}</strong>
            {row.condition && <span className="c6-step-condition">{row.condition}</span>}
            {!full && row.description && <span className="c6-step-description">{row.description}</span>}</td>
          <td data-label={headers[2]}>{row.requirement}</td>
          {full && <td data-label={headers[3]}>{row.description}</td>}
          {input('result')}{input('comment')}
          <td className="c6-sign" data-label="Done"><div>{excluded?<span title={row.exclusion_reason}>N/A</span>:
            <label className="c6-row-check" data-execution="">
              <input type="checkbox" aria-label={'Done · Step '+token} disabled={locked || isExclusionMarker(row.comment)}
                checked={row.done} onChange={event=>change({done:event.target.checked})}/>
            </label>}</div></td>
        </tr>
        {visible && <tr className="c6-detail-row"><td colSpan={width}>
          <ExecutionDetailReview edits={edits} identity={value} token={token} detail={row}
            exclude={!!active.exclude} disabled={locked} change={change} close={()=>show(undefined)}/>
        </td></tr>}
      </Fragment>;
    })}
  </>;
}
