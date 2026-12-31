import {useEffect,useState} from 'react';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {ReportChapter} from '../../api/reportChapters';
import type {ReportPlan} from '../../api/reportPreview';
import {ActionButton} from '../../components/common/Actions';
import {createPortal} from 'react-dom';
import {ReportDialog} from './ReportDialog';
import {ReceiptDetails, type ReceiptNavigate} from './ReportReceiptDetails';
import type {ReceiptModel} from './receiptModel';

export type Receipt={plan:ReportPlan;requestId:string;revision:number;summary:string;data:ReceiptModel;status:string;stats:string};
type Props={
  current:boolean; state:ReportAuthoringState; chapters:ReportChapter[]; navigate:ReceiptNavigate;
  history:Receipt[]; active:boolean; ready:boolean; autoOpen?:string; dismiss:()=>void;
};

export function ReportReceiptFeedback({current,state,chapters,navigate,history,active,ready,autoOpen,dismiss}:Props){
  const [shown,show]=useState<Receipt>();
  const [trigger,setTrigger]=useState<HTMLElement|null>(null);
  const latest=history[0];
  useEffect(()=>{if(!active)show(undefined);},[active]);
  if(!latest || state.live?.internal && !current)return null;
  const selected=shown ?? (current && ready && autoOpen===latest.requestId?latest:undefined);
  const live=selected===latest && current;
  function close(){
    show(undefined);
    setTrigger(null);
    dismiss();
  }
  function back(){
    close();
    if(trigger?.isConnected)trigger.focus({preventScroll:true});
  }
  function open(control:HTMLElement){
    setTrigger(control);
    show(latest);
  }
  const {status,stats,data}=latest;
  return <>
    <div className="report-save-feedback report-receipt-summary">
      {current && !state.live?.internal && <>
        <span role="status">{status}</span>
        {stats && <span>{stats}</span>}
        {!!data.missing && <button type="button" className="report-editor-link report-receipt-excluded"
          onClick={e=>open(e.currentTarget)}>{data.missing} not applied · Review</button>}
        {!!data.review.length && <button type="button" className="report-editor-link"
          onClick={e=>open(e.currentTarget)}>This receipt · Engineering review · {data.review.length}</button>}
      </>}
      <button type="button" className="report-editor-link" onClick={e=>open(e.currentTarget)}>
        {current?'View receipt':'View previous receipt'}
      </button>
    </div>
    {active && selected && createPortal(<ReportDialog title={live?'Save receipt':'Previous receipt'} focusHeading busy={false}
      onClose={back} returnFocusTarget={null}>
      <section className="report-receipt-details">
        {!live && <p className="report-receipt-excluded">
          Previous receipt. These values belong to an earlier version or input. Check the current report before editing.
        </p>}
        <strong>{selected.summary}</strong>
        <small>{!state.live?.internal && <>Revision {selected.data.revision} → {selected.revision} · </>}Request {selected.requestId}</small>
        <ReceiptDetails data={selected.data} state={state} chapters={chapters}
          navigate={live && ready?(...args)=>{close();navigate(...args);}:undefined}/>
      </section>
      <div className="report-receipt-controls">
        {history.length>1 && <label>Session receipts
          <select value={selected.requestId} onChange={e=>show(history.find(item=>item.requestId===e.target.value))}>
            {history.map(item=><option key={item.requestId} value={item.requestId}>
              Revision {item.revision} · {item.status} · {item.requestId.slice(0,8)}
            </option>)}
          </select>
        </label>}
        <ActionButton size="compact" variant="primary" icon="close" onClick={back}>Back to editing</ActionButton>
      </div>
    </ReportDialog>,document.body)}
  </>;
}
