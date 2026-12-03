import { useState } from 'react';
import type { ReportAuthoringState, ReportChange, ReportChangeField } from '../../api/reportAuthoring';
import type { useReportPreparation } from './useReportPreparation';
import { ReportDialog } from './ReportDialog';
import './reportPreparation.css';

type Preparation = ReturnType<typeof useReportPreparation>;

export function ReportInformationError({ preparation }: { preparation: Preparation }) {
  if (preparation.previewing) return <p role="status">Preparing Word comparison…</p>;
  return preparation.readError ? <p role="alert" className="report-workspace-blocker">
    {preparation.readError} <button type="button" onClick={preparation.retry}>Retry project information</button>
  </p> : null;
}

export function ReportStart({ state, preparation, disabled, hasReport, chooseExisting, openBasic }: {
  state: ReportAuthoringState; preparation: Preparation; disabled: boolean; hasReport: boolean;
  chooseExisting: () => void; openBasic?: () => void;
}) {
  const [mode, setMode] = useState(hasReport ? 'existing' : 'standard');
  const [file, setFile] = useState<File>();
  const [sourceId, setSourceId] = useState('');
  const references = state.sources.filter(item => item.role === 'layout_reference');
  const retainedId = references.some(item => item.source_id === sourceId) ? sourceId : '';
  const info = preparation.information;
  const dl = state.context.dl_number;
  const existing = mode === 'existing';
  const similar = mode === 'similar';
  const locked = disabled || !dl;
  const canPreview = !!info?.template_name && (!similar || !!file || !!retainedId);

  function preview() {
    if (!similar) void preparation.preview({ mode: 'standard' });
    else if (file) void preparation.preview({ mode: 'upload', file, onRetained: id => {
      setSourceId(id);
      setFile(undefined);
    } });
    else if (retainedId) void preparation.preview({ mode: 'similar', source_id: retainedId });
  }

  return <div className="report-start">
    <div className="report-start-controls">
      <label>Start from
        <select value={mode} disabled={disabled} onChange={event => { setMode(event.target.value); setFile(undefined); }}>
          <option value="standard">Standard template</option>
          <option value="similar">Similar report</option>
          <option value="existing">Existing project report</option>
        </select>
      </label>
      {similar && references.length > 0 && <label>Reference
        <select value={retainedId} disabled={locked} onChange={event => {
          setSourceId(event.target.value);
          setFile(undefined);
        }}>
          <option value="">Choose a Word file…</option>
          {references.map(source => <option key={source.source_id} value={source.source_id}>
            {source.file_name} · {source.created_at.slice(0, 16).replace('T', ' ')} · {source.source_id.slice(-6)}
          </option>)}
        </select>
      </label>}
      {similar && !retainedId && <input type="file" accept=".docx" aria-label="Similar Word report" disabled={locked}
        onChange={event => setFile(event.target.files?.[0])} />}
      {existing
        ? <button type="button" className="ui-secondary-action" aria-describedby="report-entry-expected-ltr"
            disabled={locked} onClick={chooseExisting}>Continue this project’s Word report…</button>
        : <button type="button" className="ui-primary-action" disabled={locked || !canPreview} onClick={preview}>
            Preview working copy
          </button>}
    </div>
    {(!dl || existing) && <p id="report-entry-expected-ltr" className={dl ? undefined : 'report-workspace-blocker'}>
      {dl ? 'Expected project LTR: ' + dl : 'Register this project’s LTR number before selecting a report.'}
    </p>}
    {!existing && <>
      {similar && <p>Preview retains the selected file as a reference. Only selected layout and wording can be reused in the approved template.</p>}
      <ReportInformationError preparation={preparation} />
      {!info && !preparation.readError && <p role="status">Loading project information…</p>}
      {info?.template_error && <p className="report-workspace-blocker" role="alert">{info.template_error}</p>}
      {info?.template_name && <small>Template · {info.template_name} · Creates a working copy only</small>}
      {info && <section aria-label="Project information">
        <header><h3>Project information</h3>
          {openBasic && <button type="button" className="report-editor-link" disabled={disabled} onClick={openBasic}>Open Basic Information</button>}
        </header>
        <dl>{info.fields.map(field => <div key={field.label}><dt>{field.label}</dt><dd>{field.value || '—'}</dd></div>)}</dl>
        {info.warnings.map(warning => <p key={warning}>{warning}</p>)}
      </section>}
    </>}
  </div>;
}

export function ReportChangeDialog({ preparation, busy, reload }: {
  preparation: Preparation; busy: boolean; reload: () => void;
}) {
  const { request, preview, trigger, chapter } = preparation.review!;
  const updating = request.mode === 'update';
  const focus = chapter && 'matrix:' + chapter;
  const groups = [...preview.changes].sort((a,b) => Number(b.id === focus) - Number(a.id === focus));
  const fields = (change:ReportChange) => change.fields?.length ? change.fields : [change];
  const results = (id:string) => id.startsWith('matrix:') && !['matrix:4','matrix:5'].includes(id);
  const [selected,setSelected] = useState(() => new Set(groups.flatMap(group =>
    fields(group).filter(field => field.default && (!focus || group.id === focus)).map(field => field.id))));
  const [reviewed,setReviewed] = useState(false);
  const confirming = updating && selected.size === 0 && preparation.suggestUpdate;
  const chosen = groups.flatMap(fields).filter(item => selected.has(item.id));
  const required = new Set(chosen.flatMap(item => item.requires ?? []));
  const missing = [...required].filter(id => !selected.has(id));
  const affectsResults = updating && groups.some(group => results(group.id) && fields(group).some(item => selected.has(item.id)));
  function toggle(ids:string[],checked:boolean) {
    setReviewed(false);
    setSelected(previous => {
      const next = new Set(previous);
      for (const id of ids) checked ? next.add(id) : next.delete(id);
      return next;
    });
  }
  function row(change:ReportChangeField) {
    const sameResult = results(change.id) && change.current === change.proposed
      && groups.some(group => group.requires?.includes(change.id)
        || group.fields?.some(field => field.requires?.includes(change.id)));
    return <div key={change.id} className="report-change-row" role="group" aria-label={change.label}>
      <label><input type="checkbox" disabled={busy} checked={selected.has(change.id)}
        onChange={event => toggle([change.id],event.target.checked)} />{change.label}</label>
      <div><small>Current</small>{change.current || '—'}</div>
      <div><small>Proposed</small>{sameResult
        ? 'The row text stays the same. The Chapter 5 method or condition differs. Replacing this row clears any linked result evidence.'
        : change.proposed || '—'}</div>
    </div>;
  }
  return <ReportDialog title={updating ? 'Update project information' : 'Preview working copy'}
    focusHeading busy={busy} onClose={preparation.cancel} returnFocusTarget={trigger}>
    <div className="report-change-review">
      <strong>{preview.source_name}</strong>
      {updating && <ReportInformationError preparation={preparation} />}
      {request.mode === 'similar' && <p>Check selected wording for details from the previous project.</p>}
      {preview.warnings.length > 0 && <ul>{preview.warnings.map(warning => <li key={warning}>{warning}</li>)}</ul>}
      {focus && <p>{groups.some(group => group.id === focus)
        ? 'Chapter ' + chapter + ' is shown first.' : 'No proposed Matrix changes for Chapter ' + chapter + '.'}
        {' '}Review the other chapters too. Applying records the review for the whole report.</p>}
      {preview.changes.length > 0 ? <>
        <p>{updating ? 'Select changes to apply to a new working copy. Unchecked fields keep their Word values.'
          : 'Select the changes to include in the working copy.'}</p>
        <div className="report-change-head" aria-hidden="true"><strong>Apply</strong><strong>Current</strong><strong>Proposed</strong></div>
        {groups.map(group => {
          if (!group.fields?.length) return row(group);
          const ids = group.fields.map(item => item.id);
          const all = ids.every(id => selected.has(id));
          return <section key={group.id} className="report-change-group" aria-label={group.label}>
            <label><input type="checkbox" disabled={busy} checked={all}
              ref={node => { if (node) node.indeterminate = !all && ids.some(id => selected.has(id)); }}
              onChange={event => toggle(ids,event.target.checked)} />{group.label} · Select all fields</label>
            {group.fields.map(row)}
          </section>;
        })}
      </> : updating && <p>No project changes to apply.</p>}
    </div>
    <div className="report-change-footer">
      {missing.length > 0 && <p role="alert">Also select the affected Chapter 6 changes or keep the current method. {missing.map(id =>
        groups.find(group => group.id === id)?.label ?? 'Reopen the comparison to check this result.').join(', ')}</p>}
      {affectsResults && <label><input type="checkbox" disabled={busy} checked={reviewed}
        onChange={event => setReviewed(event.target.checked)} />I reviewed the selected Chapter 6 changes</label>}
      {preparation.applyError && <p role="alert" className="report-workspace-blocker">{preparation.applyError}</p>}
      <div className="report-workspace-action-row">
        {preparation.applyError && <button type="button" disabled={busy} onClick={() => {
          preparation.cancel();
          preparation.retry();
          reload();
        }}>Reload report</button>}
        <button type="button" disabled={busy} onClick={preparation.cancel}>Cancel</button>
        <button type="button" className="primary-action" disabled={busy || !!missing.length || (affectsResults && !reviewed) || (updating && selected.size === 0 && !confirming)}
          onClick={() => void preparation.apply(chosen.map(change => change.id))}>
          {busy ? 'Preparing…' : confirming ? 'Confirm review and keep Word values' : updating ? 'Apply selected changes' : 'Create working copy'}
        </button>
      </div>
    </div>
  </ReportDialog>;
}
