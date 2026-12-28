import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {ReportChapter} from '../../api/reportChapters';
import type {ReceiptModel,ReceiptRow} from './receiptModel';
import type {ReceiptNavigate} from './useReceiptNavigation';
import './reportReceipt.css';

export type {ReceiptNavigate} from './useReceiptNavigation';
type Props={data:ReceiptModel; preview?:boolean; state:ReportAuthoringState; chapters:ReportChapter[]; navigate?:ReceiptNavigate};
const retention:Record<string,string>={
  original:'Original results',blank:'Blank',suggestion:'Blank',unverified:'Unverified',professional:'Professional information',
  evidence:'Existing evidence',unchanged:'Unchanged sections',
};

function compare(row:ReceiptRow,original:string) {
  if(row.content)return <div className="report-receipt-comparison">
    <div><b>{original}</b><span>{row.content.word}</span></div>
    <div><b>Local input</b><span>{row.content.input}</span></div>
  </div>;
  if (!row.before && !row.input)return null;
  const values=[[original,row.before],['Local wording',row.input]] as const;
  return <div className="report-receipt-comparison">
    {values.map(([title,value])=>
      <div key={title}><b>{title}</b>
        {value?<>
          <span>{value.result || '(empty)'}</span>
          <span>Comment · {value.comment || '(empty)'}</span>
        </>:<span>Not verified</span>}
      </div>)}
  </div>;
}

function destinations(row:ReceiptRow,chapters:ReportChapter[]) {
  const appendix=row.appendix;
  if(!appendix)return chapters.filter(c=>c.number===row.chapter);
  const {id,title,siblings}=appendix;
  const current=chapters.filter(c=>c.number===null && c.title===title);
  // A heading ID includes its XML index. If earlier content moved, only an
  // originally unique title can safely identify a shifted heading.
  if(siblings.length===1 && siblings[0]===id && current.length===1)return current;
  if(siblings.length!==current.length || current.some((c,i)=>c.id!==siblings[i]))return [];
  return current.filter(c=>c.id===id);
}

export function ReceiptDetails({data,preview=false,state,chapters,navigate}:Props) {
  const internal=!!state.live?.internal;
  const original=internal?'Saved report':'Original Word';
  const current=data.project===state.project_id && data.matrix===state.context.matrix_id;
  function link(row:ReceiptRow,label:string,comment=false) {
    if (!navigate || !current)return null;
    const found=destinations(row,chapters);
    if (found.length!==1)return <small>Check the current chapter.</small>;
    const t=row.target;
    const matched=t && state.context.steps.filter(step=>step.group_id===t.group &&
      step.row_id===t.row && step.step_token===t.token).length===1;
    const noStep=row.chapter===6 && !matched && row.step;
    if(noStep && comment)return null;
    const section=row.chapter===3 && row.status==='photos'?'photos':row.chapter===5?'method':
      matched && (comment || (row.before && row.input && row.before.result===row.input.result && row.before.comment!==row.input.comment))
        ?'comment':undefined;
    return <button type="button" className="report-editor-link" onClick={()=>section
      ? navigate(found[0].id,matched?t:undefined,section):navigate(found[0].id,matched?t:undefined)}>
      {noStep?'Go to Chapter 6':label}
    </button>;
  }
  function rows(items:ReceiptRow[],mode:'excluded'|'applied'|'review'|'other'){
    return <ul className="report-receipt-list">{items.map((row,i)=>{
      const label=mode==='applied'?'Go to':row.status==='photos'?'Review photos':row.chapter===5?'Review source':
        row.chapter===6?'Review step':'Go to';
      return <li key={i}>
        <div>
          <b>{row.title}</b>
          {row.description && <span>{row.description}</span>}
          {mode==='excluded' && row.status==='photos' && !row.groupOnly && <span>The original photo section is unchanged.</span>}
          {mode==='excluded' && row.chapter===5 && row.tableHeld && <span>The method table stays unchanged.</span>}
          {row.previous && <span>Check the previous confirmation against the current inputs.</span>}
          {compare(row,original)}
        </div>
        <div className="report-receipt-actions">
          {link(row,label)}
          {row.status==='basis_changed' && link({chapter:5,title:'Test methods / requirements',description:''},'Go to Chapter 5')}
        </div>
      </li>;
    })}</ul>;
  }
  const groups=new Map<string,ReceiptRow[]>();
  for(const item of data.retained){
    const key=retention[item.status ?? ''] ?? 'Other retained content';
    if(!groups.has(key))groups.set(key,[]);
    groups.get(key)!.push(item);
  }
  return <div className="report-receipt-body">
    {data.excluded.length>0 && <>
      <h3 className="report-receipt-excluded">{internal ? preview?'Would not be saved':'Not saved' : preview?'Would not be written':'Not written'} · {data.missing}</h3>
      {rows(data.excluded,'excluded')}
    </>}
    {!!data.changes.length && <>
      <h3>{preview?'Proposed results':'Updated results'}</h3>
      <ul className="report-receipt-list">{data.changes.map((row,i)=><li key={i}>
        <div>
          <b>{row.title}</b>
          {row.previous && <span>The original confirmation applies only to the previous values.</span>}
          {row.fields.map(f=><div key={f.name} className="report-receipt-field">
            <b>{f.name}</b>
            <div className="report-receipt-comparison">
              <div><b>{original}</b><span>{f.before===undefined?'Not verified':f.before || '(empty)'}</span></div>
              <div><b>Submitted value</b><span>{f.now || (f.before ? preview?'Will clear':'Cleared':'(empty)')}</span></div>
            </div>
          </div>)}
        </div>
        <div className="report-receipt-actions">
          {!row.target || row.fields.some(f=>f.name==='Result') || !row.fields.length ? link(row,'Go to'):null}
          {row.fields.some(f=>f.name==='Comment') && link(row,'Go to Comment',true)}
        </div>
      </li>)}</ul>
    </>}
    {!!data.unchanged.length && <>
      <h3>Unchanged · verified against {internal?'the saved report':'Word'}</h3>{rows(data.unchanged,'other')}
    </>}
    {!!data.applied.length && <>
      <h3>{preview?'Proposed sections':'Saved content'}</h3>{rows(data.applied,'applied')}
    </>}
    {!!data.review.length && <>
      <h3>Engineering review · {data.review.length}</h3>
      <p>{internal?'Review is separate from saving the report.':'Review is separate from writing to Word.'}</p>{rows(data.review,'review')}
    </>}
    {!!data.retained.length && <details>
      <summary>Completeness · {data.retained.length} retained</summary>
      {[...groups].map(([name,items])=><details key={name}>
        <summary>{name} · {items.length}</summary>{rows(items,'other')}
      </details>)}
    </details>}
    <p>Internal report only. Tested, engineering confirmation and release are separate.</p>
  </div>;
}
