import {useEffect, useId, useRef, useState} from 'react';
import type {CustomerDecisionField, CustomerDecisions, CustomerDestination, CustomerInspection} from '../../api/customerContent';
import './customerContentDialog.css';

function applies(field: CustomerDecisionField, choices: CustomerDecisions) {
  return !field.depends_on || choices[field.depends_on] !== 'omit';
}
export function confirmedChoices(inspection: CustomerInspection, choices: CustomerDecisions): CustomerDecisions | null {
  const result: CustomerDecisions = {};
  for (const field of inspection.fields.filter(f => applies(f, choices))) {
    const value = choices[field.id]?.trim();
    if (!value || value.length > 180 || /[\u0000-\u001f\u007f]/.test(value) || (field.kind === 'sample' && !['keep','omit'].includes(value)) ||
      (field.kind === 'temperature' && !field.options?.some(o => o.value === value))) return null;
    result[field.id] = value;
  }
  return result;
}

export function CustomerContentDialog({inspection, name, onGenerate, onCancel, destination, choosing, destinationError, onChooseFolder}: {
  inspection: CustomerInspection; name: string; onGenerate: (decisions: CustomerDecisions) => void; onCancel: () => void;
  destination?: CustomerDestination; choosing?: boolean; destinationError?: string; onChooseFolder?: () => void;
}) {
  const [choices, setChoices] = useState<CustomerDecisions>({...inspection.decisions});
  const update = (id: string, value: string) => setChoices(previous => ({...previous, [id]: value}));
  const samples = inspection.fields.filter(f => f.kind === 'sample');
  const sourceRows = new Map(inspection.samples.map(row => [row.decision_id, row]));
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
  useEffect(() => {
    const previous = document.activeElement;
    dialog.current?.focus();
    return () => { if (previous instanceof HTMLElement && previous.isConnected) previous.focus(); };
  }, []);
  return <div className="customer-content-backdrop"><div className="customer-content-dialog" role="dialog" aria-modal="true" aria-labelledby={title} tabIndex={-1} ref={dialog}
    onKeyDown={e => {
      if (e.key === 'Escape' && !choosing) onCancel();
      if (e.key !== 'Tab') return;
      const items = Array.from(e.currentTarget.querySelectorAll<HTMLElement>('input:not(:disabled), select, button:not(:disabled), summary'))
        .filter(item => item.matches('summary') || !item.closest('details:not([open])'));
      if (e.shiftKey && (document.activeElement === items[0] || document.activeElement === dialog.current)) { e.preventDefault(); items.at(-1)?.focus(); }
      if (!e.shiftKey && document.activeElement === items.at(-1)) { e.preventDefault(); items[0]?.focus(); }
    }}>
    <h2 id={title}>Customer report content</h2><p className="customer-content-source">{name}</p>
    {samples.length > 0 && <section aria-labelledby={title + '-samples'}>
      <h3 id={title + '-samples'}>Samples in the customer report</h3>
      <p>Check the samples to include. Unchecked rows below will be omitted.</p>
      <div className="customer-sample-actions">
        <button type="button" className="report-editor-link" onClick={() => selectSamples('keep')}>Include all</button>
        <button type="button" className="report-editor-link" onClick={() => selectSamples('omit')}>Omit all</button>
      </div>
      <table className="customer-sample-table" aria-labelledby={title + '-samples'}>
        <thead><tr><th scope="col">Include</th><th scope="col">Description</th><th scope="col">Part No.</th></tr></thead>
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
    {inspection.fields.filter(f => f.kind !== 'sample' && applies(f,choices)).map(f => <label key={f.id} className="customer-detail-choice">
      <strong>{f.label}</strong>{f.part_number && <span>{f.part_number}</span>}
      {f.kind === 'material' ? <>{f.value && <span>Internal material: {f.value}</span>}
        <input maxLength={180} value={choices[f.id] ?? ''} placeholder="Customer-facing material name" onChange={e => update(f.id,e.target.value)} /></>
        : <select value={choices[f.id] ?? ''} onChange={e => update(f.id,e.target.value)}>
          <option value="">Select the measured maximum</option>{f.options?.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}</select>}
    </label>)}
    <details className="customer-content-preview"><summary>Preview customer content</summary><section aria-label="Customer content preview">
      {inspection.samples.length > 0 && <table><caption>Sample description</caption><thead><tr>{['Description','Part number','Base material','Housing material'].map(h => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{inspection.samples.filter(r => !r.decision_id || choices[r.decision_id] === 'keep').map((r,i) => <tr key={i}><td>{r.description}</td><td>{r.part_number}</td>
          <td>{r.base_decision_id ? choices[r.base_decision_id] || 'Pending' : r.base_material}</td>
          <td>{r.housing_decision_id ? choices[r.housing_decision_id] || 'Pending' : r.housing_material}</td></tr>)}</tbody></table>}
      {inspection.temperatures.map((t,i) => {
        const selected = t.options?.find(o => o.value === choices[t.decision_id || '']);
        const rows = t.decision_id ? (selected ? selected.rows ?? [selected.cells] : []) : t.rows;
        return <table key={i}><caption>{t.label}</caption><thead><tr>{t.headers.map((h,j) => <th key={j}>{h}</th>)}</tr></thead>
          <tbody>{rows.map((row,k) => <tr key={k}>{row.map((v,j) => <td key={j}>{v}</td>)}</tr>)}</tbody></table>;
      })}</section></details>
    {inspection.local_save && <section className="customer-save-destination" aria-label="Save location">
      {destination && <p>{destination.path}</p>}
      <button type="button" className="ui-secondary-action" disabled={choosing} onClick={onChooseFolder}>
        {destination ? 'Change folder…' : 'Choose save folder…'}
      </button>
      {choosing && <p role="status">Checking save location…</p>}
      {destinationError && <p role="alert">{destinationError}</p>}
      {destination?.exists && <p role="status">A customer report already exists at this location. The existing file will be kept in History before replacement.</p>}
    </section>}
    <footer><button type="button" className="ui-secondary-action" disabled={choosing} onClick={onCancel}>Cancel</button>
      <button type="button" className="ui-primary-action" disabled={!valid || !!choosing || !!(inspection.local_save && !destination)}
        onClick={() => valid && onGenerate(valid)}>
        {destination?.exists ? 'Keep old copy and replace' : 'Generate Word copy'}
      </button></footer>
  </div></div>;
}
