import { UiIcon } from "../../components/common/UiIcon";
import {useEffect, useId, useRef, useState} from 'react';
import type {CustomerDecisionField, CustomerDecisions, CustomerDestination, CustomerInspection, CustomerSaveMode} from '../../api/customerContent';
import './customerContentDialog.css';

type Inspection = CustomerInspection & {
  linked_table_notes?: {id:string;chapter:number;text:string}[];
};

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

export function confirmedChoices(inspection: Inspection, choices: CustomerDecisions): CustomerDecisions | null {
  const result: CustomerDecisions = {};
  for (const field of inspection.fields) {
    if (!applies(field, choices)) continue;
    const value = confirmedValue(field, choices);
    if (value === null) return null;
    result[field.id] = value;
  }
  for (const note of inspection.linked_table_notes ?? []) {
    if (choices[note.id] !== 'include') return null;
    result[note.id] = 'include';
  }
  return result;
}

export function CustomerContentDialog({inspection, name, onGenerate, onCancel, destination, checkingDestination, destinationError, projectSave, draft,requireBackup,recoverableOverwrite}: {
  requireBackup?:boolean;
  recoverableOverwrite?: boolean;
  inspection: Inspection; name: string;
  onGenerate: (decisions: CustomerDecisions, mode?: CustomerSaveMode, draft?: CustomerDecisions) => void; onCancel: () => void;
  destination?: CustomerDestination; checkingDestination?: boolean; destinationError?: string; projectSave?: boolean; draft?: CustomerDecisions;
}) {
  const [choices, setChoices] = useState<CustomerDecisions>({...inspection.decisions, ...draft});
  const update = (id: string, value: string) => setChoices(previous => ({...previous, [id]: value}));
  const localTools = inspection.local_save === true;
  const compact = localTools || projectSave === true;
  const samples = inspection.fields.filter(field => field.kind === 'sample');
  const pendingDetails = inspection.fields.filter(field => field.kind !== 'sample' && applies(field, choices)
    && (!compact || confirmedValue(field, inspection.decisions) === null));
  const sourceRows = new Map(inspection.samples.map(row => [row.decision_id, row]));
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
  const projectTarget = projectSave ? inspection.customer_destination : undefined;
  const hasExistingReport = localTools ? Boolean(destination?.exists) : Boolean(projectTarget?.existing_sha256);
  const unavailable = !valid || checkingDestination || (localTools && !destination);
  const overwrite = recoverableOverwrite ? 'Overwrite' : 'Overwrite without backup';
  const saveLabel = hasExistingReport ? overwrite : 'Save';

  function generateCopy(mode: CustomerSaveMode) {
    if (!valid) return;
    if (projectSave) onGenerate(valid, mode, choices);
    else if (localTools) onGenerate(valid, mode);
    else onGenerate(valid);
  }
  useEffect(() => {
    const previous = document.activeElement;
    dialog.current?.focus();
    return () => { if (previous instanceof HTMLElement && previous.isConnected) previous.focus(); };
  }, []);
  return <div className="customer-content-backdrop" data-report-workspace={projectSave || undefined}><div className={compact ? 'customer-content-dialog customer-content-dialog-compact' : 'customer-content-dialog'} role="dialog" aria-modal="true" aria-labelledby={title} tabIndex={-1} ref={dialog}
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
            <td>{description}</td><td>{part || '—'}</td>
          </tr>;
        })}</tbody>
      </table>
    </section>}
    {pendingDetails.map(renderDetail)}
    {inspection.linked_table_notes?.map(note=><label key={note.id} className="customer-detail-choice">
      <strong>Chapter {note.chapter} · Include this note in the customer report</strong>
      <span className="customer-note-choice"><input type="checkbox" checked={choices[note.id]==='include'}
        onChange={e=>update(note.id,e.target.checked?'include':'')} /><span>{note.text}</span></span>
      <small>To change the note or its marker, cancel and review the original table.</small>
    </label>)}
    {!compact && <details className="customer-content-preview"><summary>Preview customer content</summary><section aria-label="Customer content preview">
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
    {projectTarget?.existing_sha256 && <p className="customer-save-message">{projectTarget.file_name} already exists.
      {recoverableOverwrite && ' Overwriting replaces any changes made in Word.'}</p>}
    <footer>
      <button type="button" className="ui-secondary-action" disabled={checkingDestination} onClick={onCancel}>Cancel</button>
      {!(hasExistingReport && requireBackup) && <button type="button" className={hasExistingReport ? 'ui-secondary-action' : 'ui-primary-action'}
        disabled={unavailable} onClick={() => generateCopy(hasExistingReport ? 'overwrite' : 'save')}>
        {projectSave && <UiIcon name="save" />}{compact ? saveLabel : 'Generate Word copy'}
      </button>}
      {(localTools || hasExistingReport) && <button type="button" className="ui-primary-action" disabled={unavailable || !hasExistingReport}
        title={destination && !hasExistingReport ? 'No existing customer report in the source folder.' : undefined}
        onClick={() => generateCopy('archive')}>{projectSave && <UiIcon name="archive" />}Keep old copy and replace</button>}
    </footer>
  </div></div>;
}
