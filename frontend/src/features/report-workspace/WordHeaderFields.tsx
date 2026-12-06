import {useId,useState,type ReactNode} from 'react';
import type {ChapterBlock,ChapterEdit,HeaderSources,ReportHeaderField} from '../../api/reportChapters';
import {UiIcon} from '../../components/common/UiIcon';
import {HeaderDate,PreparedTitle,Testers} from './WordHeaderControls';
import {isHeaderField,isProjectField,projectKeys,projectLabels,readDate,readRange,wordDate,wordRange,type headerDateFeedback} from './wordHeaderValues';

type Props = {
  blocks:ChapterBlock[];
  edits:Record<string,ChapterEdit>;
  onEdit:(id:string,change:Pick<ChapterEdit,'text'>)=>void;
  header?:HeaderSources;
  projectInformationAction?:ReactNode;
  feedback?:ReturnType<typeof headerDateFeedback>;
  retainedProject:ReportHeaderField[];
};

const people=['tested_by','prepared_by','prepared_title','approved_by','approved_title'];
const dates=['dates_tested','report_date'];
const labels:Record<string,string>={prepared_by:'Prepared by',approved_by:'Approved by',approved_title:'Approved by title',...projectLabels};

export function WordHeaderFields({blocks,edits,onEdit,header,projectInformationAction,feedback,retainedProject}:Props) {
  const projectDetailsId=useId();
  const [projectDetails,setProjectDetails]=useState<{source:string;open:boolean}>();
  const fields=blocks.filter(isHeaderField);
  if (!fields.length && !header) return <p>This Word copy has no header text to display.</p>;
  const value=(field:ReportHeaderField)=>edits[field.id]?.text ?? field.text;
  const set=(field:ReportHeaderField,text:string)=>onEdit(field.id,{text});

  function fieldControl(field:ReportHeaderField) {
    const key=field.field_key;
    const projectField=header && isProjectField(key);
    const label=header && Object.hasOwn(labels,key)?labels[key]:field.label;
    if (!field.editable || projectField) {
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

  function variants(rows:ReportHeaderField[],alwaysLabel=false) {
    const groups=new Map<string,ReportHeaderField[]>();
    for (const field of rows) {
      if (!groups.has(field.header_variant)) groups.set(field.header_variant,[]);
      groups.get(field.header_variant)!.push(field);
    }
    return Array.from(groups,([variant,items])=><div key={variant} className="report-header-variant">
      {variant && (alwaysLabel || groups.size>1) && <h4>{variant}</h4>}
      <div className="report-header-grid">{items.map(fieldControl)}</div>
    </div>);
  }

  const first=fields.filter(field=>field.header_area==='first');
  const continuation=fields.filter(field=>field.header_area==='continuation');
  if (!header) return <div className="report-header-areas">
    {!!first.length && <section aria-label="First-page header"><h3>First-page header</h3>{variants(first,true)}</section>}
    {!!continuation.length && <section aria-label="Continuation headers"><h3>Continuation headers</h3>{variants(continuation,true)}</section>}
  </div>;

  const dateFields=first.filter(field=>dates.includes(field.field_key)).sort((a,b)=>dates.indexOf(a.field_key)-dates.indexOf(b.field_key));
  const team=first.filter(field=>people.includes(field.field_key)).sort((a,b)=>people.indexOf(a.field_key)-people.indexOf(b.field_key));
  const extra=first.filter(field=>!isProjectField(field.field_key) && !dateFields.includes(field) && !team.includes(field));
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
  const {project,word_values:projected}=header;
  const detailsOpen=projectDetails?.source===header.source_sha256
    ? projectDetails.open : header.pending || !!header.needs_word_review?.length;
  function wordDifferences(key:keyof typeof projectLabels) {
    const values=first.filter(field=>field.field_key===key)
      .map(field=>key==='report_number' ? projected?.[field.id] ?? field.text : field.text);
    return [...new Set(values)].filter(text=>text!==project[key]);
  }
  return <div className="report-header-areas report-header-compact">
    <section aria-label="Project">
      <div className="report-header-heading">
        <details className="report-header-disclosure" open={detailsOpen} onToggle={event=>{
          const open=event.currentTarget.open;
          if (open!==detailsOpen) setProjectDetails({source:header.source_sha256,open});
        }}>
          <summary className="report-editor-link" aria-expanded={detailsOpen} aria-controls={projectDetailsId}>
            <UiIcon name="chevron-down" />Project details
          </summary>
        </details>
        <div className="report-header-project-actions">
          {projectInformationAction}
          {!header.basic_confirmed && <span className="report-header-unconfirmed" title="Basic Information is pending confirmation">Unconfirmed</span>}
        </div>
      </div>
      <div id={projectDetailsId} hidden={!detailsOpen}>
        {detailsOpen && <dl className="report-header-grid report-header-project-values">{projectKeys.map(key=><div key={key} className={'report-header-field report-header-'+key}>
          <dt>{projectLabels[key]}</dt><dd>{project[key] || '—'}</dd>
          {wordDifferences(key).map(text=><dd key={text} className="report-header-word-value">Word · <span>{text || '—'}</span></dd>)}
        </div>)}</dl>}
      </div>
      {!!header.needs_word_review?.length && <p role="alert">Check these fields in Word · {header.needs_word_review.map(key=>labels[key] ?? key).join(', ')}</p>}
      {!!retainedProject.length && <div role="alert">
        Earlier unsaved project fields are now read-only. Copy these edits to Basic Information if needed, then use the project values.
        {retainedProject.map(field=><p key={field.id}>{field.label} · <span>{value(field)}</span></p>)}
        <button type="button" className="ui-secondary-action" onClick={()=>retainedProject.forEach(field=>set(field,field.text))}>Use project values</button>
      </div>}
    </section>
    {!!dateFields.length && <section aria-label="Dates">
      <div className="report-header-heading"><h3>Dates</h3>
        {canUseSchedule && <button type="button" className="report-editor-link" onClick={useSchedule}
          title={scheduleFields.map(field=>field.field_key==='report_date'?wordDate(schedule.report_date):wordRange(schedule.start,schedule.end)).join(' · ')}>Use Schedule dates</button>}
      </div>
      {canUseSchedule && scheduleFields.length<dateFields.length &&
        <small>Schedule applies only to {scheduleFields[0].field_key==='report_date'?'the report date':'the test period'}.</small>}
      {variants(dateFields)}
      {feedback?.error && <p role="alert">{feedback.error}</p>}
      {feedback?.warning && <p role="status">{feedback.warning}</p>}
    </section>}
    {!!team.length && <section aria-label="People">{variants(team)}</section>}
    {!!extra.length && <details><summary>Other header fields</summary>{variants(extra,true)}</details>}
    {!!continuation.length && <details><summary>Continuation headers</summary>{variants(continuation,true)}</details>}
  </div>;
}
