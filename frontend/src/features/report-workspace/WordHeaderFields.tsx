import type {ChapterBlock,ChapterEdit,HeaderSources,ReportHeaderField} from '../../api/reportChapters';
import {HeaderDate,PreparedTitle,Testers} from './WordHeaderControls';
import {isHeaderField,isProjectField,projectLabels,type headerTextPlan,readDate,readRange,wordDate,wordRange,type headerDateFeedback} from './wordHeaderValues';

type Props = {
  blocks:ChapterBlock[];
  edits:Record<string,ChapterEdit>;
  onEdit:(id:string,change:Pick<ChapterEdit,'text'>)=>void;
  header?:HeaderSources;
  textPlan?:ReturnType<typeof headerTextPlan>;
  feedback?:ReturnType<typeof headerDateFeedback>;
  discardUnavailable:()=>void;
};

const people=['prepared_by','prepared_title','approved_by','approved_title'];
const dates=['dates_tested','report_date'];
const labels:Record<string,string>={prepared_by:'Prepared by',approved_by:'Approved by',approved_title:'Approved by title',...projectLabels};

export function WordHeaderFields({blocks,edits,onEdit,header,textPlan,feedback,discardUnavailable}:Props) {
  const fields=blocks.filter(isHeaderField);
  if (!fields.length && !header) return <p>This Word copy has no header text to display.</p>;
  const value=(field:ReportHeaderField)=>edits[field.id]?.text ?? field.text;
  const set=(field:ReportHeaderField,text:string)=>onEdit(field.id,{text});

  function fieldControl(field:ReportHeaderField) {
    const key=field.field_key;
    const projectField=header && isProjectField(key);
    const label=header && Object.hasOwn(labels,key)?labels[key]:field.label;
    if (!field.editable || field.report_number_alias || projectField) {
      const linked=field.linked_field_id && edits[field.linked_field_id]?.text;
      const displayed=header ? header.word_values?.[field.id] ?? field.text :
        linked!==undefined && field.linked_prefix!==undefined && field.linked_suffix!==undefined
          ? field.linked_prefix+linked+field.linked_suffix : field.text;
      return <div key={field.id} className="report-header-field"><span>{label}</span><p>{displayed || '—'}</p></div>;
    }
    const input={value:value(field),change:(text:string)=>set(field,text)};
    if (header && field.header_area==='first') {
      if (dates.includes(key)) return <HeaderDate key={field.id} {...input} range={key==='dates_tested'}/>;
      if (key==='tested_by') return <Testers key={field.id} {...input} original={field.text}/>;
      if (key==='prepared_title') return <PreparedTitle key={field.id} {...input}/>;
    }
    return <label key={field.id} className="report-header-field">
      <span>{label}</span>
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
    return Array.from(groups,([variant,items])=><div key={variant} className="report-header-variant">
      {variant && (alwaysLabel || groups.size>1) && <h4>{variant}</h4>}
      <div className={`report-header-grid ${gridClass}`}>{items.map(fieldControl)}</div>
    </div>);
  }

  const first=fields.filter(field=>field.header_area==='first');
  const continuation=fields.filter(field=>field.header_area==='continuation');
  if (!header || !textPlan) return <div className="report-header-areas">
    {!!first.length && <section aria-label="First-page header"><h3>First-page header</h3>{variants(first,true)}</section>}
    {!!continuation.length && <section aria-label="Continuation headers"><h3>Continuation headers</h3>{variants(continuation,true)}</section>}
  </div>;

  const dateFields=first.filter(field=>dates.includes(field.field_key)).sort((a,b)=>dates.indexOf(a.field_key)-dates.indexOf(b.field_key));
  const testFields=[...dateFields,...first.filter(field=>field.field_key==='tested_by')];
  const team=first.filter(field=>people.includes(field.field_key)).sort((a,b)=>people.indexOf(a.field_key)-people.indexOf(b.field_key));
  const extra=first.filter(field=>!isProjectField(field.field_key) && !testFields.includes(field) && !team.includes(field));
  const schedule=header.schedule;
  // A shared schedule cannot decide between covers or replace annotated Word periods.
  const scheduleFields=dateFields.filter(field=>{
    if (!field.editable || dateFields.filter(item=>item.field_key===field.field_key).length!==1) return false;
    const parse=field.field_key==='report_date'?readDate:readRange;
    return parse(field.text)!==null && parse(value(field))!==null;
  });
  const canUseSchedule=schedule && new Set(scheduleFields.map(field=>field.header_variant)).size===1;
  function useSchedule() {
    if (!schedule || !canUseSchedule) return;
    for (const field of scheduleFields) {
      set(field,field.field_key==='report_date'?wordDate(schedule.report_date):wordRange(schedule.start,schedule.end));
    }
  }
  const reviewKeys=new Set(header.needs_word_review);
  for (const input of textPlan.inputs) if (!input.target) reviewKeys.add(input.key);
  const numbers=first.filter(field=>field.field_key==='report_number');
  return <div className="report-header-areas report-header-compact">
    <section aria-label="Report title and requestor">
      <div className="report-header-identity">
        {textPlan.inputs.map(({key,rows,target,invalid})=><div key={key} className="report-header-field">
          {target ? <label>
            <span>{projectLabels[key]}</span>
            <textarea rows={2} value={value(target)} aria-invalid={invalid || undefined}
              onChange={event=>set(target,event.target.value)}/>
          </label> : <>
            <span>{projectLabels[key]}</span>
            {rows.length ? rows.map(field=><div key={field.id}>
              {rows.length>1 && <small>{field.header_variant}</small>}
              <p>{field.text || '—'}</p>
            </div>) : <p>Unavailable in this header</p>}
          </>}
          {invalid && <p role="alert">Remove tabs and line breaks from {projectLabels[key]}. Long text wraps automatically.</p>}
        </div>)}
      </div>
      {(header.pending || reviewKeys.has('report_number')) && numbers.map(field=>
        <p key={field.id}>Word report number · <span>{header.word_values?.[field.id] ?? field.text}</span></p>)}
      {!!reviewKeys.size && <p role="alert">Check these fields in Word · {[...reviewKeys].map(key=>labels[key] ?? key).join(', ')}</p>}
      {!!textPlan.unavailable.length && <div role="alert">
        These earlier edits have no editable Word field. Copy or export them before discarding them to continue.
        {textPlan.unavailable.map(edit=><p key={edit.id}>{fields.find(field=>field.id===edit.id)?.label ?? edit.id} · <span>{edit.text}</span></p>)}
        <button type="button" className="ui-secondary-action" onClick={discardUnavailable}>Discard unavailable edits</button>
      </div>}
    </section>
    {!!testFields.length && <section aria-label={dateFields.length?'Dates':'Testers'}>
      {!!dateFields.length && <div className="report-header-heading"><h3>Dates</h3>
        {canUseSchedule && <button type="button" className="report-editor-link" onClick={useSchedule}
          title={scheduleFields.map(field=>field.field_key==='report_date'?wordDate(schedule.report_date):wordRange(schedule.start,schedule.end)).join(' · ')}>Use Schedule dates</button>}
      </div>}
      {canUseSchedule && scheduleFields.length<dateFields.length &&
        <small>Schedule applies only to {scheduleFields[0].field_key==='report_date'?'the report date':'the test period'}.</small>}
      {variants(testFields,false,'report-header-testing-grid')}
      {feedback?.error && <p role="alert">{feedback.error}</p>}
      {feedback?.warning && <p role="status">{feedback.warning}</p>}
    </section>}
    {!!team.length && <section aria-label="People">{variants(team,false,'report-header-people-grid')}</section>}
    {!!extra.length && <details><summary>Other header fields</summary>{variants(extra,true)}</details>}
    {!!continuation.length && <details><summary>Continuation headers</summary>{variants(continuation,true)}</details>}
  </div>;
}
