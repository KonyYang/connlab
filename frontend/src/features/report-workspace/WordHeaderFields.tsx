import { ActionButton } from '../../components/common/Actions';
import type {ChapterBlock,ChapterEdit,HeaderSources,ReportHeaderField} from '../../api/reportChapters';
import {HeaderDate,PreparedTitle,RoleTitleLabel} from './WordHeaderControls';
import {isHeaderField,isProjectField,projectLabels,type headerTextPlan,type headerDateFeedback} from './wordHeaderValues';

type Props = {
  blocks:ChapterBlock[];
  edits:Record<string,ChapterEdit>;
  onEdit:(id:string,change:Pick<ChapterEdit,'text'>)=>void;
  header?:HeaderSources;
  textPlan?:ReturnType<typeof headerTextPlan>;
  feedback?:ReturnType<typeof headerDateFeedback>;
  discardUnavailable?:()=>void;
  standalone?:boolean;
};

const people=['prepared_by','prepared_title','approved_by','approved_title'];
const dates=['dates_tested','report_date'];
const labels:Record<string,string>={tested_by:'Tested by',prepared_by:'Prepared by',approved_by:'Approved by',approved_title:'Approved by title',...projectLabels};

export function WordHeaderFields({blocks,edits,onEdit,header,textPlan,feedback,discardUnavailable,standalone=false}:Props) {
  const fields=blocks.filter(isHeaderField);
  if (!fields.length && !header) return <p>This Word copy has no header text to display.</p>;
  const value=(field:ReportHeaderField)=>edits[field.id]?.text ?? field.text;
  const set=(field:ReportHeaderField,text:string)=>onEdit(field.id,{text});

  function fieldControl(field:ReportHeaderField) {
    const key=field.field_key;
    const projectField=header && isProjectField(key);
    const label=(header || standalone) && Object.hasOwn(labels,key)?labels[key]:field.label;
    const titleRole=key==='prepared_title'?'Prepared by':key==='approved_title'?'Approved by':null;
    const labelContent=(header || standalone) && field.header_area==='first' && titleRole
      ? <RoleTitleLabel role={titleRole}/> : <span>{label}</span>;
    if (!field.editable || field.report_number_alias || projectField) {
      const linked=field.linked_field_id && edits[field.linked_field_id]?.text;
      const displayed=header ? header.word_values?.[field.id] ?? field.text :
        linked!==undefined && field.linked_prefix!==undefined && field.linked_suffix!==undefined
          ? field.linked_prefix+linked+field.linked_suffix : field.text;
      return <div key={field.id} className="report-header-field">{labelContent}<p>{displayed || '—'}</p></div>;
    }
    const input={value:value(field),change:(text:string)=>set(field,text)};
    if ((header || standalone) && field.header_area==='first') {
      if (dates.includes(key)) return <HeaderDate key={field.id} {...input} original={field.text} range={key==='dates_tested'}/>;
      if (header && key==='prepared_title') return <PreparedTitle key={field.id} {...input}
        value={edits[field.id]?.text ?? header.word_values?.[field.id] ?? field.text}/>;
    }
    return <label key={field.id} className="report-header-field">
      {labelContent}
      <textarea rows={Math.max(1,Math.min(4,input.value.split('\n').length))} value={input.value}
        onChange={event=>input.change(event.target.value)}/>
    </label>;
  }

  function variants(rows:ReportHeaderField[],alwaysLabel=false,gridClass='') {
    const groups=new Map<string,ReportHeaderField[]>();
    for (const field of rows) {
      if (!groups.has(field.header_variant)) groups.set(field.header_variant,[]);
      groups.get(field.header_variant)!.push(field);
    }
    return Array.from(groups,([variant,items])=>{
      const singleRow=gridClass==='report-header-people-grid' && items.length===people.length
        && items.every((field,index)=>field.editable && field.field_key===people[index]);
      return <div key={variant} className="report-header-variant">
        {variant && (alwaysLabel || groups.size>1) && <h4>{variant}</h4>}
        <div className={`report-header-grid ${gridClass}${singleRow?' report-header-people-single-row':''}`}>{items.map(fieldControl)}</div>
      </div>;
    });
  }

  const first=fields.filter(field=>field.header_area==='first');
  const continuation=fields.filter(field=>field.header_area==='continuation');
  if (!standalone && (!header || !textPlan)) return <div className="report-header-areas">
    {!!first.length && <section aria-label="First-page header"><h3>First-page header</h3>{variants(first,true)}</section>}
    {!!continuation.length && <section aria-label="Continuation headers"><h3>Continuation headers</h3>{variants(continuation,true)}</section>}
  </div>;

  const dateFields=first.filter(field=>dates.includes(field.field_key)).sort((a,b)=>dates.indexOf(a.field_key)-dates.indexOf(b.field_key));
  const testFields=[...dateFields,...first.filter(field=>field.field_key==='tested_by')];
  const team=first.filter(field=>people.includes(field.field_key)).sort((a,b)=>people.indexOf(a.field_key)-people.indexOf(b.field_key));
  const extra=first.filter(field=>!isProjectField(field.field_key) && !field.linked_field_id
    && !testFields.includes(field) && !team.includes(field));
  const identity=textPlan?.inputs ?? (['report_number','title','requestor'] as const).map(key=>{
    const rows=first.filter(field=>field.field_key===key);
    const target=rows.length===1 && rows[0].editable ? rows[0] : undefined;
    return {key,rows,target,invalid:false};
  });
  const reviewKeys=new Set(header?.needs_word_review);
  for (const input of identity) if (!input.target) reviewKeys.add(input.key);
  const numbers=first.filter(field=>field.field_key==='report_number'
    && (header?.word_values?.[field.id]!==undefined || reviewKeys.has('report_number')));
  const unavailable=textPlan?.unavailable ?? [];
  return <div className="report-header-areas report-header-compact">
    <section aria-label="Report identity">
      <div className="report-header-identity">
        {header && <label className="report-header-field">
          <span>LTR</span>
          <input type="text" value={header.project.report_number} readOnly />
        </label>}
        {identity.map(({key,rows,target,invalid})=><div key={key} className="report-header-field">
          {target ? <label>
            <span>{projectLabels[key]}</span>
            {key==='report_number'
              ? <input type="text" value={value(target)} onChange={event=>set(target,event.target.value)}/>
              : <textarea rows={2} value={value(target)} aria-invalid={invalid || undefined}
                onChange={event=>set(target,event.target.value)}/>}
          </label> : <>
            <span>{projectLabels[key]}</span>
            {rows.length ? rows.map(field=><div key={field.id}>
              {rows.length>1 && <small>{field.header_variant}</small>}
              <p>{field.text || '—'}</p>
            </div>) : <p>Unavailable in this header</p>}
          </>}
          {key==='title' && target && header?.project.title && value(target)!==header.project.title &&
            <ActionButton icon="edit" variant="quiet" size="compact" title={header.project.title}
              onClick={()=>set(target,header.project.title)}>Use project title</ActionButton>}
          {invalid && <p role="alert">Remove tabs and line breaks from {projectLabels[key]}. Long text wraps automatically.</p>}
        </div>)}
      </div>
      {header && numbers.map(field=>
        <p key={field.id}>Word report number · <span>{header.word_values?.[field.id] ?? field.text}</span></p>)}
      {!!reviewKeys.size && <p role="alert">Check these fields in Word · {[...reviewKeys].map(key=>labels[key] ?? key).join(', ')}</p>}
      {!!unavailable.length && <div role="alert">
        These earlier edits have no editable Word field. Copy or export them before discarding them to continue.
        {unavailable.map(edit=><p key={edit.id}>{fields.find(field=>field.id===edit.id)?.label ?? edit.id} · <span>{edit.text}</span></p>)}
        <button type="button" className="ui-secondary-action" onClick={discardUnavailable}>Discard unavailable edits</button>
      </div>}
    </section>
    {!!testFields.length && <section aria-label={dateFields.length?'Dates':'Testers'}>
      {variants(testFields,false,'report-header-testing-grid')}
      {feedback?.error && <p role="alert">{feedback.error}</p>}
      {feedback?.warning && <p role="status">{feedback.warning}</p>}
    </section>}
    {!!team.length && <section aria-label="People">{variants(team,false,'report-header-people-grid')}</section>}
    {!!extra.length && <details><summary>Other header fields</summary>{variants(extra,true)}</details>}
  </div>;
}
