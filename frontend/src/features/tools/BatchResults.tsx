import { useState } from 'react';
import type { LocalFolderEncryptionResult } from '../../api/client';
import { UiIcon } from '../../components/common/UiIcon';

type Batch = Extract<LocalFolderEncryptionResult, { cancelled: false }>;
type Entry = Batch['entries'][number];

function guidance(entry: Entry) {
  if (entry.reason.startsWith('Excel files must start')) return 'Check the project ID before renaming the workbook.';
  if (entry.status === 'Skipped' && /_Secured/i.test(entry.file) && !/original/i.test(entry.reason)) return 'Use the original file if another copy is needed.';
  if (entry.status === 'Failed' && !/check|close|retry/i.test(entry.reason)) return 'Check file access and retry.';
  return '';
}

function Entries({ items, outputs = false }: { items: Entry[]; outputs?: boolean }) {
  return <div className="batch-entries" tabIndex={0}>
    <table><thead><tr><th>Status</th><th>File</th><th>{outputs ? 'Output' : 'Reason & next step'}</th></tr></thead>
      <tbody>{items.map(item => <tr key={item.file}>
        <td className={outputs ? 'tools-feedback-success' : item.status === 'Failed' ? 'tools-feedback-error' : 'tools-feedback-warning'}>{item.status}</td>
        <td>{item.file}</td><td>{outputs ? item.output : <>{item.reason} {guidance(item)}</>}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}

export function BatchResults({ result }: { result: Batch }) {
  const { folder, summary: { succeeded, failed, skipped }, entries } = result;
  const [copy, setCopy] = useState('Copy path');
  const [open, setOpen] = useState(failed > 0 && !succeeded);
  const [outputs, setOutputs] = useState(false);
  const issues = failed + skipped > 0;
  const empty = !issues && !succeeded;
  async function copyPath() {
    try {
      await navigator.clipboard.writeText(folder);
      setCopy('Copied');
    } catch { setCopy('Select the path and copy manually'); }
  }
  return <div className="batch-result">
    <div className="record-actions">
      <span role="status" className={empty || issues ? 'tools-feedback-warning' : 'tools-feedback-success'}>
        {empty ? 'No files to process. Choose a folder containing Office files.' :
          <>{!succeeded && 'No files were encrypted. '}{succeeded} encrypted · {failed} failed · {skipped} skipped.</>}
      </span>
      <span className="batch-path">{folder}</span>
      <button type="button" onClick={copyPath}><UiIcon name="copy" /> {copy}</button>
      {!empty && <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? 'Hide details' : issues ? 'View details' : 'View outputs'}
      </button>}
    </div>
    {open && <>
      {issues && <Entries items={[...entries.filter(e => e.status === 'Failed'), ...entries.filter(e => e.status === 'Skipped')]} />}
      {issues && succeeded > 0 && <button type="button" aria-expanded={outputs} onClick={() => setOutputs(!outputs)}>
        Encrypted files ({succeeded}) · Output paths
      </button>}
      {(!issues || outputs) && <Entries outputs items={entries.filter(e => e.status === 'Encrypted')} />}
    </>}
  </div>;
}
