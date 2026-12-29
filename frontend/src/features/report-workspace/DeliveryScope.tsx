import { useEffect, useState } from 'react';
import { getReportDeliveryHistory, type InterimDeliveryScope, type ReportDeliveryOperation } from '../../api/reportAuthoringDelivery';
import { boundResourceUrl } from '../../api/runtime';
import { downloadReportVersion, type InternalReportVersion, type ReportMatrixStep } from '../../api/reportAuthoring';
import { ActionButton } from '../../components/common/Actions';
import { downloadBlob } from './downloadBlob';

const keyOf = (step: InterimDeliveryScope['steps'][number]) => JSON.stringify([step.group_id, step.row_id, step.step_token]);

export function DeliveryScope({ steps, matrixId, value, disabled, onChange, internalOnly }: {
  steps: ReportMatrixStep[]; matrixId: string; value: InterimDeliveryScope | null; disabled: boolean;
  onChange: (value: InterimDeliveryScope | null) => void;
  internalOnly?: boolean;
}) {
  const selected = new Set(value?.steps.map(keyOf));
  const groups = new Map<string, ReportMatrixStep[]>();
  for (const step of steps) {
    const group = groups.get(step.group_id);
    if (group) group.push(step); else groups.set(step.group_id, [step]);
  }
  function toggle(rows: ReportMatrixStep[], checked: boolean) {
    for (const row of rows) { if (checked) selected.add(keyOf(row)); else selected.delete(keyOf(row)); }
    onChange({ matrix_id: matrixId, steps: steps.filter(step => selected.has(keyOf(step))).map(
      ({ group_id, row_id, step_token }) => ({ group_id, row_id, step_token })), conclusions_checked: false });
  }
  return <fieldset disabled={disabled}><legend>{internalOnly ? 'Chapter check scope' : 'Delivery scope'}</legend>
    <label>Report type <select value={value ? 'interim' : 'final'} onChange={event =>
      onChange(event.target.value === 'final' ? null : { matrix_id: matrixId, steps: [], conclusions_checked: false })}>
      <option value="final">Final — full Matrix</option><option value="interim" disabled={!steps.length}>Interim — selected steps</option>
    </select></label>
    {value && <><p>Select the steps covered by the reviewed conclusions.</p>
      {Array.from(groups, ([groupId, rows]) => <div key={groupId}>
        <label><input type="checkbox" checked={rows.every(step => selected.has(keyOf(step)))} onChange={event =>
          toggle(rows, event.target.checked)} />Group {rows[0].group_label}</label>
        <details><summary>Choose steps ({rows.length})</summary>{rows.map(row =>
          <label key={keyOf(row)}><input type="checkbox" checked={selected.has(keyOf(row))}
            onChange={event => toggle([row], event.target.checked)} />Step {row.step_token} · {row.test_item}</label>)}</details>
      </div>)}
    </>}
  </fieldset>;
}

export function DeliveryHistory({ projectId, revision, versions }: {
  projectId: string; revision: number; versions?: InternalReportVersion[];
}) {
  const [open, setOpen] = useState(false);
  const [history, setHistory] = useState<ReportDeliveryOperation[] | null>(null);
  const [error, setError] = useState('');
  const [downloading, setDownloading] = useState(false);
  useEffect(() => {
    let current = true;
    if (open) {
      setHistory(null); setError('');
      void getReportDeliveryHistory(projectId).then(items => { if (current) setHistory(items); })
        .catch(reason => { if (current) setError(reason instanceof Error ? reason.message : 'Delivery history is unavailable.'); });
    }
    return () => { current = false; };
  }, [open, projectId, revision]);
  const seen = new Set(history?.filter(item=>item.formal_release===true)
    .flatMap(item => item.items.filter(file => file.role === 'internal').map(file => file.sha256)));
  const earlierIssued = (versions ?? []).flatMap(version => {
    if (!version.issued || !version.output_id || seen.has(version.sha256)) return [];
    seen.add(version.sha256);
    return [{...version, outputId:version.output_id}];
  });
  async function downloadIssued(outputId:string,filename:string) {
    setDownloading(true);
    setError('');
    try {
      const response=await downloadReportVersion(projectId,outputId);
      downloadBlob(response.blob,filename);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The issued file is unavailable.');
    } finally {
      setDownloading(false);
    }
  }
  return <details open={open} onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Delivery history</summary>
    {error && <p role="alert">{error}</p>}
    {open && !history && !error && <p role="status">Checking saved Word files…</p>}
    {history?.length === 0 && !earlierIssued.length && <p>No completed report pairs.</p>}
    {history?.map(item => <section key={item.operation_id}>
      <h4>{item.formal_release===true
        ? (item.scope?.kind==='interim'?'Issued Interim report':'Issued Final report')
        : (item.scope?.kind==='interim'?'Interim delivery':'Recorded delivery')} {item.revision_id || ''}</h4>
      {item.saved_at && <time dateTime={item.saved_at}>{item.saved_at}</time>}
      {item.scope ? <details><summary>Groups {Array.from(new Set(item.scope.steps.map(step => step.group_label))).join(', ')}</summary>
        <p>Matrix {item.scope.matrix_id} · {item.scope.steps.length} steps</p>
        <p>Operation <code>{item.operation_id}</code></p>
        <ul>{item.scope.steps.map(step => <li key={keyOf(step)}>Group {step.group_label} · Step {step.step_token} · {step.test_item}</li>)}</ul>
      </details> : <p>Scope snapshot unavailable</p>}
      <ul>{item.items.map(file => <li key={file.role}>{file.download_url
        ? <a href={(import.meta.env.VITE_API_BASE_URL ?? '') + boundResourceUrl(file.download_url)} download>{file.file_name}</a>
        : <span>{file.file_name} · missing or changed</span>}
        {file.sha256 && <details><summary>SHA-256</summary><code>{file.sha256}</code></details>}</li>)}</ul>
    </section>)}
    {open && !!earlierIssued.length && <section aria-label="Earlier issued versions">
      <h4>Earlier issued versions</h4>
      <ul>{earlierIssued.map(version => <li key={version.outputId}>
        <span>{version.file_name} · Version {version.revision}</span>{' '}
        <ActionButton size="compact" icon="download" disabled={downloading}
          aria-label={'Download issued version '+version.revision}
          onClick={()=>void downloadIssued(version.outputId,version.file_name)}>Download</ActionButton>
      </li>)}</ul>
    </section>}
  </details>;
}
