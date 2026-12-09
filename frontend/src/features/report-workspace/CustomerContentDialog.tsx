import {useEffect, useId, useRef, useState} from 'react';
import type {CustomerDecisionField, CustomerDecisions, CustomerDestination, CustomerInspection, CustomerSaveMode} from '../../api/customerContent';
import './customerContentDialog.css';

function applies(field: CustomerDecisionField, choices: CustomerDecisions) {
  return !field.depends_on || choices[field.depends_on] !== 'omit';
}
function confirmedValue(field: CustomerDecisionField, choices: CustomerDecisions) {
  const value = choices[field.id]?.trim();
  if (!value || value.length > 180 || /[\u0000-\u001f\u007f]/.test(value)) return null;
  if (field.kind === 'sample' && value !== 'keep' && value !== 'omit') return null;
  if (field.kind === 'temperature' && !field.options?.some(option => option.value === value)) return null;
  return value;
}

export function confirmedChoices(inspection: CustomerInspection, choices: CustomerDecisions): CustomerDecisions | null {
  const result: CustomerDecisions = {};
  for (const field of inspection.fields) {
    if (!applies(field, choices)) continue;
    const value = confirmedValue(field, choices);
    if (value === null) return null;
    result[field.id] = value;
  }
  return result;
}

export function CustomerContentDialog({inspection, name, onGenerate, onCancel, destination, checkingDestination, destinationError, projectSave}: {
  inspection: CustomerInspection; name: string;
  onGenerate: (decisions: CustomerDecisions, mode?: CustomerSaveMode, draft?: CustomerDecisions) => void; onCancel: () => void;
  destination?: CustomerDestination; checkingDestination?: boolean; destinationError?: string; projectSave?: boolean;
}) {
  const [choices, setChoices] = useState<CustomerDecisions>({...inspection.decisions});
  const update = (id: string, value: string) => setChoices(previous => ({...previous, [id]: value}));
  const localTools = inspection.local_save === true;
  const compact = localTools || projectSave;
  const samples = inspection.fields.filter(field => field.kind === 'sample');
  const pendingDetails = inspection.fields.filter(field => field.kind !== 'sample' && applies(field, choices)
    && (!localTools || confirmedValue(field, inspection.decisions) === null));
  const sourceRows = new Map(inspection.samples.map(row => [row.decision_id, row]));
  const sampleIds = new Set(samples.map(sample => sample.id));
  const isSampleMaterial = (field: CustomerDecisionField) =>
    projectSave && field.kind === 'material' && sampleIds.has(field.depends_on ?? '');
  function renderDetail(field: CustomerDecisionField) {
    return <label key={field.id} className="customer-detail-choice">
      <strong>{field.label}</strong>{field.part_number && <span>{field.part_number}</span>}
      {field.kind === 'material' ? <>{field.value && <span>Internal material: {field.value}</span>}
        <input maxLength={180} value={choices[field.id] ?? ''} placeholder="Customer-facing material name" onChange={e => update(field.id,e.target.value)} /></>
        : <select value={choices[field.id] ?? ''} onChange={e => update(field.id,e.target.value)}>
          <option value="">Select the measured maximum</option>
          {field.options?.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}</select>}
    </label>;
  }
  const selectSamples = (value: 'keep' | 'omit', id?: string) => {
    setChoices(previous => {
      const next = {...previous};
      for (const row of samples) {
        next[row.id] = id ? (row.id === id ? value : previous[row.id] ?? 'omit') : value;
      }
      return next;
    });
  };
  const valid = confirmedChoices(inspection, choices);
  const dialog = useRef<HTMLDivElement>(null);
  const title = useId();
  const samplesLabel = compact ? title : title + '-samples';
  const hasExistingReport = localTools && destination?.exists;
  const projectTarget = projectSave ? inspection.customer_destination : undefined;
  const archiveProject = Boolean(projectTarget?.existing_sha256);
  const unavailable = !valid || checkingDestination || (localTools && !destination);
  const saveLabel = hasExistingReport ? 'Overwrite without backup' : archiveProject ? 'Keep old copy and replace' : 'Save';

  function generateNewCopy() {
    if (!valid) return;
    if (localTools) onGenerate(valid, hasExistingReport ? 'overwrite' : 'save');
    else if (projectSave) onGenerate(valid, archiveProject ? 'archive' : 'save', choices);
    else onGenerate(valid);
  }
  useEffect(() => {
    const previous = document.activeElement;
    dialog.current?.focus();
    return () => { if (previous instanceof HTMLElement && previous.isConnected) previous.focus(); };
  }, []);
  return <div className="customer-content-backdrop"><div className={localTools ? 'customer-content-dialog customer-content-dialog-tools' : projectSave ? 'customer-content-dialog customer-content-dialog-project' : 'customer-content-dialog'} role="dialog" aria-modal="true" aria-labelledby={title} tabIndex={-1} ref={dialog}
    onKeyDown={e => {
      if (e.key === 'Escape' && !checkingDestination) onCancel();
      if (e.key !== 'Tab') return;
      const items = Array.from(e.currentTarget.querySelectorAll<HTMLElement>('input:not(:disabled), select, button:not(:disabled), summary'))
        .filter(item => item.matches('summary') || !item.closest('details:not([open])'));
      if (e.shiftKey && (document.activeElement === items[0] || document.activeElement === dialog.current)) { e.preventDefault(); items.at(-1)?.focus(); }
      if (!e.shiftKey && document.activeElement === items.at(-1)) { e.preventDefault(); items[0]?.focus(); }
    }}>
    <h2 id={title}>{compact ? (samples.length ? 'Sample description for customer report' : 'Generate customer report') : 'Customer report content'}</h2>
    {!compact && <p className="customer-content-source">{name}</p>}
    {samples.length > 0 && <section aria-labelledby={samplesLabel}>
      {!compact && <h3 id={samplesLabel}>Samples in the customer report</h3>}
      {!compact && <p>Check the samples to include. Unchecked rows below will be omitted.</p>}
      {!compact && <div className="customer-sample-actions">
        <button type="button" className="report-editor-link" onClick={() => selectSamples('keep')}>Include all</button>
        <button type="button" className="report-editor-link" onClick={() => selectSamples('omit')}>Omit all</button>
      </div>}
      <table className="customer-sample-table" aria-labelledby={samplesLabel}>
        <thead><tr><th scope="col" aria-label="Include">{compact ? null : 'Include'}</th>
          <th scope="col">Description</th><th scope="col">Part No.</th></tr></thead>
        <tbody>{samples.map(row => {
          const original = sourceRows.get(row.id);
          const description = original?.description ?? row.label;
          const part = original?.part_number ?? row.part_number;
          return <tr key={row.id}>
            <td><input type="checkbox" aria-label={`Include ${description}${part ? ` · ${part}` : ''}`}
              checked={choices[row.id] === 'keep'} onChange={e => selectSamples(e.target.checked ? 'keep' : 'omit', row.id)} /></td>
            <td>{description}{projectSave && pendingDetails.filter(field => isSampleMaterial(field) && field.depends_on === row.id)
              .map(renderDetail)}</td><td>{part || '—'}</td>
          </tr>;
        })}</tbody>
      </table>
    </section>}
    {pendingDetails.filter(field => !isSampleMaterial(field)).map(renderDetail)}
    {(!compact || (projectSave && pendingDetails.some(field => field.kind === 'temperature'))) && <details className="customer-content-preview"><summary>Preview customer content</summary><section aria-label="Customer content preview">
      {inspection.samples.length > 0 && <table><caption>Sample description</caption><thead><tr>{['Description','Part number','Base material','Housing material'].map(h => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{inspection.samples.filter(r => !r.decision_id || choices[r.decision_id] === 'keep').map((r,i) => <tr key={i}><td>{r.description}</td><td>{r.part_number}</td>
          <td>{r.base_decision_id ? choices[r.base_decision_id] || 'Pending' : r.base_material}</td>
          <td>{r.housing_decision_id ? choices[r.housing_decision_id] || 'Pending' : r.housing_material}</td></tr>)}</tbody></table>}
      {inspection.temperatures.map((t,i) => {
        const selected = t.options?.find(o => o.value === choices[t.decision_id || '']);
        const rows = t.decision_id ? (selected ? selected.rows ?? [selected.cells] : []) : t.rows;
        return <table key={i}><caption>{t.label}</caption><thead><tr>{t.headers.map((h,j) => <th key={j}>{h}</th>)}</tr></thead>
          <tbody>{rows.map((row,k) => <tr key={k}>{row.map((v,j) => <td key={j}>{v}</td>)}</tr>)}</tbody></table>;
      })}</section></details>}
    {checkingDestination && <p className="customer-save-message" role="status">Checking customer report…</p>}
    {destinationError && <p className="customer-save-message" role="alert">{destinationError}</p>}
    {archiveProject && <p className="customer-save-message">A copy of {projectTarget?.file_name} will be kept in History.</p>}
    <footer>
      <button type="button" className="ui-secondary-action" disabled={checkingDestination} onClick={onCancel}>Cancel</button>
      <button type="button" className={hasExistingReport ? 'ui-secondary-action' : 'ui-primary-action'}
        disabled={unavailable} onClick={generateNewCopy}>
        {compact ? saveLabel : 'Generate Word copy'}
      </button>
      {localTools && <button type="button" className="ui-primary-action" disabled={unavailable || !hasExistingReport}
        title={destination && !hasExistingReport ? 'No existing customer report in the source folder.' : undefined}
        onClick={() => hasExistingReport && valid && onGenerate(valid, 'archive')}>Keep old copy and replace</button>}
    </footer>
  </div></div>;
}
