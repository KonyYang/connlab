import { useState, type ReactNode } from 'react';
import { openReportTemplate, type ReportAuthoringState, type ReportCandidate, type ReportProjectInformation } from '../../api/reportAuthoring';
import { boundResourceUrl } from '../../api/runtime';
import { UiIcon } from '../../components/common/UiIcon';
import { ProjectPurposeDraft } from './ProjectPurposeDraft';
import { ReportInformationError } from './ReportPreparation';
import type { StartOptions, useReportPreparation } from './useReportPreparation';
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

function ProjectSummary({info,number,disabled,open}: {
  info:ReportProjectInformation;number:string;disabled:boolean;open?:()=>void;
}) {
  const remaining = info.fields.filter(item => item.label !== 'Report no.');
  const missing = remaining.filter(item => !item.value?.trim() || item.value === '[To be confirmed]').map(item => item.label);
  const status = (ready:boolean) => <span className={'report-start-tag' + (ready ? '' : ' pending')}>{ready ? 'Confirmed' : 'Pending'}</span>;
  return <section className="report-start-info" aria-label="Project information">
    <header><h3>Project information</h3>
      {open && <button type="button" className="report-editor-link" aria-label="Edit project information" disabled={disabled} onClick={open}>
        <UiIcon name="edit" />Edit
      </button>}
    </header>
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
  </section>;
}

const modes = [['standard','Standard template','file'],['similar','Similar report','copy'],['existing','Existing report','folder']] as const;

export function ReportStart({state,preparation,disabled,dirty,onDirtyChange,resume,chooseExisting,openBasic,currentPath}: {
  currentPath?:string;
  state:ReportAuthoringState;preparation:ReturnType<typeof useReportPreparation>;disabled:boolean;dirty:boolean;
  onDirtyChange:(dirty:boolean) => void;resume:ReactNode;chooseExisting:()=>void;openBasic?:()=>void;
}) {
  const [mode,setMode] = useState(resume ? 'existing' : 'standard');
  const [candidate,setCandidate] = useState<ReportCandidate>();
  const [file,setFile] = useState<File>();
  const [sourceId,setSourceId] = useState('');
  const references = state.sources.filter(item => item.role === 'layout_reference');
  const retainedId = references.some(item => item.source_id === sourceId) ? sourceId : '';
  const info = preparation.information;
  const dl = state.context.dl_number;
  const existing = mode === 'existing';
  const similar = mode === 'similar';
  const locked = disabled || !dl;
  const canPreview = !!info?.template_name && !info.template_error && (!similar || !!candidate || !!file || !!retainedId);

  function start(options:StartOptions) {
    if (!similar) void preparation.preview({mode:'standard'},undefined,options);
    else if (candidate) void preparation.preview({mode:'library',candidate_id:candidate.candidate_id,onRetained:id => {
      setSourceId(id);setCandidate(undefined);
    }},undefined,options);
    else if (file) void preparation.preview({mode:'upload',file,onRetained:id => {
      setSourceId(id);
      setFile(undefined);
    }},undefined,options);
    else if (retainedId) void preparation.preview({mode:'similar',source_id:retainedId},undefined,options);
  }

  return <div className="report-start">
    <h2>{existing ? 'Continue an existing report' : 'Create internal report'}</h2>
    <div className="report-start-modes" role="group" aria-label="Start from">
      {modes.map(([id,label,icon]) => <button key={id} type="button" aria-pressed={mode === id}
        disabled={disabled || (dirty && id === 'existing')} onClick={() => {if (mode !== id) {setMode(id);setFile(undefined);}}}>
        {mode === id ? <span aria-hidden="true">✓</span> : <UiIcon name={icon} />}{label}
      </button>)}
    </div>
    {(!dl || existing) && <p id="report-entry-expected-ltr" className={dl ? undefined : 'report-workspace-blocker'}>
      {dl ? 'Expected project LTR: ' + dl : 'Register this project’s LTR number before selecting a report.'}
    </p>}
    {existing && <>{resume}
      <ReportCandidates projectId={state.project_id} scope="project" currentPath={currentPath} disabled={locked}
        select={item => void preparation.continueCandidate(item.candidate_id)} />
      <button type="button" className="ui-secondary-action" aria-describedby="report-entry-expected-ltr"
        disabled={locked} onClick={chooseExisting}>Continue this project’s Word report…</button>
    </>}
    {!existing && <>
      {similar && <section>
        {candidate ? <div className="report-candidate">
          <div><strong>{candidate.file_name}</strong><small>{candidate.relative_path}</small></div>
          <button type="button" className="report-editor-link" disabled={disabled} onClick={() => setCandidate(undefined)}>Change reference</button>
        </div> : <>
        <ReportCandidates projectId={state.project_id} scope="library" disabled={locked}
          select={item => {setCandidate(item);setFile(undefined);setSourceId('');}} />
        <div className="report-start-controls">
        {!!references.length && <label>Reference
          <select value={retainedId} disabled={locked} onChange={event => {setSourceId(event.target.value);setFile(undefined);}}>
            <option value="">Choose a Word file…</option>
            {references.map(source => <option key={source.source_id} value={source.source_id}>
              {source.file_name} · {source.created_at.slice(0,16).replace('T',' ')} · {source.source_id.slice(-6)}
            </option>)}
          </select>
        </label>}
        {!retainedId && <input type="file" accept=".docx" aria-label="Similar Word report" disabled={locked}
          onChange={event => setFile(event.target.files?.[0])} />}
        </div></>}
        <p>Preview retains the file as a reference. Select the content to reuse in the approved template.</p>
      </section>}
      <ReportInformationError preparation={preparation} />
      {!info && !preparation.readError && <p role="status">Loading project information…</p>}
      {info && <>
        <TemplateLine info={info} disabled={disabled} />
        <ProjectSummary info={info} number={dl} disabled={disabled || dirty} open={openBasic} />
      </>}
      <ProjectPurposeDraft projectId={state.project_id} disabled={disabled} onDirtyChange={onDirtyChange}
        startup={{info,onSaved:preparation.retry,actions:(savePurpose,purposeLocked,reviewBlank) =>
          <footer className="report-start-footer">
            <span>{dirty ? 'Preview or create saves your Purpose edits.' : 'Creates a working copy only.'}</span>
            <button type="button" className="ui-secondary-action" disabled={locked || purposeLocked || !canPreview}
              onClick={() => start({savePurpose,create:false})}>Preview</button>
            {!similar && <button type="button" className="ui-primary-action" disabled={locked || purposeLocked || !canPreview}
              onClick={() => start({savePurpose,create:!reviewBlank})}>Create report</button>}
          </footer>}} />
    </>}
  </div>;
}
