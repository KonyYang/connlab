import { useState } from 'react';
import type { ReportChange, ReportChangeField } from '../../api/reportAuthoring';
import { preparationFields as fields, type useReportPreparation } from './useReportPreparation';
import { ReportDialog } from './ReportDialog';
import { ReportPreviewSections } from './ReportPreviewSections';
import './reportPreparation.css';

type Preparation = ReturnType<typeof useReportPreparation>;

export function ReportInformationError({ preparation }: { preparation: Preparation }) {
  if (preparation.previewing) return <p role="status">Preparing Word comparison…</p>;
  return preparation.readError ? <p role="alert" className="report-workspace-blocker">
    {preparation.readError} <button type="button" onClick={preparation.retry}>Retry project information</button>
  </p> : null;
}

function PreviewWarnings({warnings}:{warnings:string[]}) {
  const details = warnings.filter(message => /^Historical report .*?(Replace historical illustration|Excluded historical section|Historical block \d+ requires review)/i.test(message));
  const primary = warnings.filter(message => !details.includes(message));
  return <>
    {!!primary.length && <ul>{primary.map((message,i) => <li key={i}>{message}</li>)}</ul>}
    {!!details.length && <details><summary>Review excluded sections and historical illustrations ({details.length})</summary>
      <ul>{details.map((message,i) => <li key={i}>{message}</li>)}</ul>
    </details>}
  </>;
}

export function ReportChangeDialog({ internal, preparation, busy, reload }: {
  internal?:boolean; preparation: Preparation; busy: boolean; reload: () => void;
}) {
  const { request, preview, trigger, chapter } = preparation.review!;
  const updating = request.mode === 'update';
  const importing = request.mode === 'import';
  const samples = updating && request.scope === 'samples';
  const focus = !samples && chapter && 'matrix:' + chapter;
  const groups = [...preview.changes].sort((a,b) => Number(b.id === focus) - Number(a.id === focus));
  const results = (id:string) => id.startsWith('matrix:') && !['matrix:4','matrix:5'].includes(id);
  const [selected,setSelected] = useState(() => new Set(groups.flatMap(group =>
    fields(group).filter(field => !importing && field.default && !group.id.startsWith('reuse.') && (!focus || group.id === focus)).map(field => field.id))));
  const [reviewed,setReviewed] = useState(false);
  const confirming = updating && !samples && selected.size === 0 && preparation.suggestUpdate;
  const chosen = groups.flatMap(fields).filter(item => selected.has(item.id));
  const required = new Set(chosen.flatMap(item => item.requires ?? []));
  const missing = [...required].filter(id => !selected.has(id));
  const affectsResults = (updating || importing) && groups.some(group => results(group.id) && fields(group).some(item => selected.has(item.id)));
  function toggle(ids:string[],checked:boolean) {
    setReviewed(false);
    setSelected(previous => {
      const next = new Set(previous);
      for (const id of ids) {
        if (checked) {
          if (id === 'purpose') next.delete('reuse.purpose');
          if (id === 'reuse.purpose') next.delete('purpose');
          next.add(id);
        } else next.delete(id);
      }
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
  function groupRows(group:ReportChange) {
          if (!group.fields?.length) return row(group);
          const ids = group.fields.map(item => item.id);
          const all = ids.every(id => selected.has(id));
          return <section key={group.id} className="report-change-group" aria-label={group.label}>
            <label><input type="checkbox" disabled={busy} checked={all}
              ref={node => { if (node) node.indeterminate = !all && ids.some(id => selected.has(id)); }}
              onChange={event => toggle(ids,event.target.checked)} />{group.label} · Select all fields</label>
            {group.fields.map(row)}
          </section>;
  }
  return <ReportDialog title={samples ? 'Compare sample information' : updating ? 'Update project information' : importing ? 'Import report content' : 'Review draft'}
    focusHeading busy={busy} onClose={preparation.cancel} returnFocusTarget={trigger}>
    <div className="report-change-review">
      <strong>{preview.source_name}</strong>
      {!updating && !importing && <p>Applying rebuilds the draft. You can preview it before saving it to Word.</p>}
      {updating && <ReportInformationError preparation={preparation} />}
      {request.mode === 'similar' && <p>Check selected wording for details from the previous project.</p>}
      <PreviewWarnings warnings={preview.warnings} />
      {focus && <p>{groups.some(group => group.id === focus)
        ? 'Chapter ' + chapter + ' is shown first.' : 'No proposed Matrix changes for Chapter ' + chapter + '.'}
        {' '}Review the other chapters too. Applying records the review for the whole report.</p>}
      {preview.changes.length > 0 ? <>
        <p>{importing ? 'Only checked content will change. Review names, dates and references before applying.' : updating ? internal?'Select changes to apply to the internal report. Unchecked fields keep their saved values.':'Select changes to apply to the project report. Unchecked fields keep their Word values.'
          : 'Select the changes to include in the new draft.'}</p>
        <div className="report-change-head" aria-hidden="true"><strong>Apply</strong><strong>Current</strong><strong>Proposed</strong></div>
        {updating ? groups.map(groupRows) : <ReportPreviewSections changes={groups} render={groupRows}
          selected={selected} choose={toggle} disabled={busy} importing={importing} />}
      </> : (updating || importing) && <p>{importing?'No supported differences to import.':'No project changes to apply.'}</p>}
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
        <button type="button" className="primary-action" disabled={busy || !!missing.length || (affectsResults && !reviewed) || ((updating || importing) && selected.size === 0 && !confirming)}
          onClick={() => void preparation.apply(chosen.map(change => change.id))}>
          {busy ? 'Preparing…' : confirming ? internal?'Confirm review and keep saved values':'Confirm review and keep Word values' : updating ? 'Apply selected changes' : importing ? 'Apply selected content' : 'Apply to draft'}
        </button>
      </div>
    </div>
  </ReportDialog>;
}
