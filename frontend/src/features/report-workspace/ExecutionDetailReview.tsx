import {useEffect,useLayoutEffect,useRef,useState} from 'react';
import {ActionBar,ActionButton,IconButton} from '../../components/common/Actions';
import {reportSourceDownloadUrl} from '../../api/reportAuthoring';
import {getDetailReferences,type DetailReference,type ExecutionDetail,type WorksheetIdentity} from '../../api/resultsWorksheet';
import {isExclusionMarker} from './worksheetReplies';
import type {WorksheetEdits} from './worksheetEdits';

type Props={
  edits:WorksheetEdits;identity:WorksheetIdentity;token:string;detail:ExecutionDetail;exclude:boolean;
  disabled:boolean;change:(patch:Partial<ExecutionDetail>)=>void;close:()=>void;
};
type LinkProps=Pick<Props,'edits'|'identity'|'disabled'> & {add:(item:DetailReference)=>void};

function LinkPicker({edits,identity,disabled,add}:LinkProps) {
  const [list,set]=useState<DetailReference[]>();
  const [issue,report]=useState('');
  const [attempt,refresh]=useState(0);
  const [index,choose]=useState('');
  const [section,stage]=useState('');
  const {group_id,row_id,step_token}=identity;
  useEffect(()=>{
    const stop=new AbortController();
    report('');
    void getDetailReferences(edits.data.project_id,edits.data.matrix_id,{group_id,row_id,step_token},stop.signal)
      .then(result=>{if(!stop.signal.aborted) set(result.references);})
      .catch(cause=>{if(!stop.signal.aborted) report(cause instanceof Error?cause.message:'Could not read references.');});
    return ()=>stop.abort();
  },[edits,group_id,row_id,step_token,attempt]);
  if (issue) return <div role="alert" className="rs-error">{issue}
    <ActionButton size="compact" icon="refresh" onClick={()=>refresh(n=>n+1)}>Retry</ActionButton></div>;
  if (!list) return <small role="status">Reading references…</small>;
  if (!list.length) return <small>No linked tables, figures or source data are available for this step.</small>;
  const selected=index===''?undefined:list[Number(index)];
  return <div className="rs-line">
    <label>Reference<select value={index} disabled={disabled} onChange={event=>choose(event.target.value)}>
      <option value="">Choose a table, figure or source</option>
      {list.map((item,i)=><option key={item.kind+item.id} value={i}>{item.label}</option>)}
    </select></label>
    <label>Section or stage<input value={section} maxLength={500} disabled={disabled} placeholder="Optional"
      onChange={event=>stage(event.target.value)}/></label>
    <ActionButton size="compact" disabled={disabled || !selected}
      onClick={()=>selected && add({...selected,section:section.trim() || undefined})}>Add link</ActionButton>
  </div>;
}

export function ExecutionDetailReview({edits,identity,token,detail,exclude,disabled,change,close}:Props) {
  const [reason,set]=useState('');
  const [pending,ask]=useState(false);
  const [picker,choose]=useState(false);
  const panel=useRef<HTMLDivElement>(null);
  const na=!!detail.exclusion_reason;
  const confirm=!na && (pending || exclude || isExclusionMarker(detail.comment));
  const links=detail.references ?? [];
  useLayoutEffect(()=>{
    const node=panel.current;
    if (!node) return;
    const input=confirm?node.querySelector('textarea'):null;
    (input ?? node).focus({preventScroll:true});
    node.scrollIntoView?.({block:'nearest',inline:'nearest'});
  },[confirm]);
  return <div ref={panel} className="rs-review" tabIndex={-1} role="region" aria-label={'Details for '+token}
    onKeyDown={event=>{if (event.key==='Escape' && !event.nativeEvent.isComposing) close();}}>
    <div className="rs-line">
      <strong>Step {token} · {detail.test}</strong>
      {detail.method && <span>{detail.method}</span>}
      {detail.samples && <span>Samples · {detail.samples}</span>}
      <IconButton icon="close" variant="quiet" label={'Close details for '+token} onClick={close}/>
    </div>
    {na?<div className="rs-line">
      <span>N/A · {detail.exclusion_reason}</span>
      {detail.result && <span>Retained result · {detail.result}</span>}
      <ActionButton size="compact" icon="undo" disabled={disabled} onClick={()=>{change({exclusion_reason:''});close();}}>Restore detail</ActionButton>
    </div>:confirm?<div className="rs-line">
      <label className="rs-stretch">Reason for N/A<textarea maxLength={2000} rows={1} value={reason} disabled={disabled}
        onChange={event=>set(event.target.value)}/></label>
      <ActionButton disabled={disabled || !reason.trim()} size="compact" variant="primary" onClick={()=>{
        change({exclusion_reason:reason.trim(),...(isExclusionMarker(detail.comment) && {comment:'',auto_comment:false})});close();
      }}>Confirm N/A</ActionButton>
      <ActionButton size="compact" variant="quiet" onClick={close}>Cancel</ActionButton>
    </div>:<>
      {(detail.issue || detail.customer_exemption) && <label>Customer exemption
        <textarea rows={1} maxLength={500} value={detail.customer_exemption || ''} disabled={disabled}
          onChange={event=>change({customer_exemption:event.target.value})}/></label>}
      {links.map((item,index)=><div key={item.kind+item.id+index} className="rs-line">
        {item.kind==='source' && !item.id.startsWith('measurement-')
          ? <a download href={reportSourceDownloadUrl(edits.data.project_id,item.id)} title="Download original source">{item.label}</a>
          : <span>{item.label}</span>}
        <label>Section or stage<input maxLength={500} value={item.section ?? ''} disabled={disabled} onChange={event=>{
          const references=links.map((link,i)=>i===index?{...link,section:event.target.value}:link);
          change({references});
        }}/></label>
        <IconButton label={'Remove link to '+item.label} icon="close" variant="quiet" disabled={disabled}
          onClick={()=>change({references:links.filter((_,i)=>i!==index)})}/>
      </div>)}
      {picker && <LinkPicker {...{edits,identity,disabled}} add={item=>{
        if (!links.some(link=>link.id===item.id && link.kind===item.kind && link.section===item.section))
          change({references:[...links,item]});
        choose(false);
      }}/>}
      <ActionBar label={'Detail actions for '+token}>
        <ActionButton size="compact" icon="plus" disabled={disabled} onClick={()=>choose(!picker)}>
          {picker?'Cancel link':'Link reference'}</ActionButton>
        <ActionButton size="compact" variant="quiet" disabled={disabled} onClick={()=>ask(true)}>Mark N/A</ActionButton>
      </ActionBar>
    </>}
  </div>;
}
