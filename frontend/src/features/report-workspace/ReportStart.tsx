import { useState } from 'react';
import { openReportTemplate, type ReportAuthoringState, type ReportProjectInformation } from '../../api/reportAuthoring';
import { boundResourceUrl } from '../../api/runtime';
import { UiIcon } from '../../components/common/UiIcon';
import type { useReportPreparation } from './useReportPreparation';
import { ReportCandidates } from './ReportCandidates';
import './reportStart.css';

function TemplateLine({info,disabled}: {info:ReportProjectInformation;disabled:boolean}) {
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  async function open() {
    if (!info.template_url || busy) return;
    setBusy(true);setError('');
    try { await openReportTemplate(info.template_url); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Unable to open the template in Word.'); }
    finally {setBusy(false);}
  }
  if (info.template_error) return <p role="alert" className="report-workspace-blocker">{info.template_error}</p>;
  return <div className="report-template">
    <span className="report-word-icon" aria-hidden="true">W</span>
    <span>{info.template_name?.replace(/\.docx$/i,'')}</span>
    {info.template_url && <button type="button" className="report-editor-link" disabled={busy || disabled}
      title="Open a read-only copy in Word" onClick={() => void open()}>View template <span aria-hidden="true">↗</span></button>}
    {error && info.template_url && <p role="alert">{error} <a download href={(import.meta.env.VITE_API_BASE_URL ?? '') + boundResourceUrl(info.template_url)}>Download template</a></p>}
  </div>;
}

function ProjectSummary({info,number}: {info:ReportProjectInformation;number:string}) {
  const remaining = info.fields.filter(item => item.label !== 'Report no.');
  const missing = remaining.filter(item => !item.value?.trim() || item.value === '[To be confirmed]').map(item => item.label);
  const status = (ready:boolean) => <span className={'report-start-tag' + (ready ? '' : ' pending')}>{ready ? 'Confirmed' : 'Pending'}</span>;
  return <>
    <dl className="report-start-status">
      <div><dt>Report no.</dt><dd>{info.fields.find(item => item.label === 'Report no.')?.value || number || '—'}</dd></div>
      <div><dt>Basic Information</dt><dd>{status(info.basic_confirmed)}</dd></div>
      <div><dt>Matrix</dt><dd>{status(info.matrix_ready)}</dd></div>
    </dl>
    {!!missing.length && <p className="report-start-pending"><span aria-hidden="true">⚠</span> Can be added later · {missing.join(', ')}</p>}
    <details><summary>View project details</summary>
      <dl>{remaining.map(field => <div key={field.label}><dt>{field.label}</dt><dd>{field.value || 'Pending'}</dd></div>)}</dl>
      {info.warnings.map(warning => <p key={warning}>{warning}</p>)}
    </details>
  </>;
}

export function ProjectDetails({info,number,disabled,open,update}:{
  info?:ReportProjectInformation;number:string;disabled:boolean;open?:()=>void;update:()=>void;
}) {
  return <details className="report-project-details report-start"><summary aria-label="Project information and template">Project<span className="report-wide-only"> information and template</span></summary>
    <section className="report-start-info" aria-label="Project information">
      <header><h3>Project information</h3>
        {open && <button type="button" className="report-editor-link" aria-label="Edit project information" disabled={disabled} onClick={open}>
          <UiIcon name="edit" />Edit
        </button>}
        <button type="button" className="ui-secondary-action" disabled={disabled} onClick={update}
          title="Compare project information with the report" aria-label="Update project information…">Update…</button>
      </header>
      {info && <ProjectSummary info={info} number={number}/>}
    </section>
    {info && <TemplateLine info={info} disabled={disabled}/>}
  </details>;
}

export function ReportStart({state,preparation,disabled,chooseExisting,adoptPrevious,begin}: {
  state:ReportAuthoringState;preparation:ReturnType<typeof useReportPreparation>;disabled:boolean;
  chooseExisting:()=>void;adoptPrevious:()=>void;begin:()=>void;
}) {
  const prior=state.live?.legacy_source;
  return <div className="report-start">
    {prior && <p>Previous project file · {prior.file_name}{' '}
      <button type="button" className="ui-secondary-action" disabled={disabled} onClick={adoptPrevious}>Use previous project file</button>{' '}
      <button type="button" className="report-editor-link" disabled={disabled} onClick={begin}>Use standard template</button>
    </p>}
    <h2>Existing project report</h2>
    <p id="expected-ltr">{state.context.dl_number ? 'Expected project LTR: '+state.context.dl_number : 'Register this project’s LTR number before selecting a report.'}</p>
    <ReportCandidates projectId={state.project_id} scope="project" disabled={disabled}
      select={item=>void preparation.continueCandidate(item.candidate_id)}/>
    <button type="button" className="ui-secondary-action" disabled={disabled || !state.context.dl_number}
      aria-describedby="expected-ltr" onClick={chooseExisting}>Choose a local Word report…</button>
  </div>;
}
