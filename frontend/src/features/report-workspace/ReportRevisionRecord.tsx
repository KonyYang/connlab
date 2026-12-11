import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { createReportRevision, previewReportRevision, type ReportAuthoringState, type ReportRevisionPreview } from '../../api/reportAuthoring';
import type { ReportChapter } from '../../api/reportChapters';
import { ReportDialog } from './ReportDialog';
import './reportRevisionRecord.css';

const historyHeadings = ['Revision level', 'Affected pages', 'Description', 'Revision date'];

export function ReportRevisionRecord({ projectId, state, chapter, disabled, beginOperation, onChanged, onDialogChange }: {
  projectId: string;
  state: ReportAuthoringState;
  chapter: ReportChapter;
  disabled: boolean;
  beginOperation: () => (() => void) | null;
  onChanged: (state: ReportAuthoringState) => void;
  onDialogChange: (open: boolean) => void;
}) {
  const output = state.outputs.at(-1);
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const [preview, setPreview] = useState<ReportRevisionPreview>();
  const [affectedPages, setAffectedPages] = useState('All');
  const [description, setDescription] = useState('');
  const [revisionDate, setRevisionDate] = useState('');
  const [datesTested, setDatesTested] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      onDialogChange(false);
    };
  }, [onDialogChange]);

  function close() {
    setTrigger(null);
    onDialogChange(false);
  }

  async function run(action: () => Promise<void>) {
    if (disabled || busy) return;
    const finish = beginOperation();
    if (!finish) return;
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (cause) {
      if (mounted.current) setError(cause instanceof Error ? cause.message : 'Unable to create the report revision.');
    } finally {
      finish();
      if (mounted.current) setBusy(false);
    }
  }

  function source() {
    return { expected_revision: state.revision, output_id: output!.output_id };
  }

  function open(button: HTMLButtonElement) {
    void run(async () => {
      onDialogChange(true);
      setTrigger(button);
      setPreview(undefined);
      setAffectedPages('All');
      setDescription('');
      setRevisionDate('');
      const review = await previewReportRevision(projectId, source());
      if (!mounted.current) return;
      setDatesTested(review.dates_tested);
      setPreview(review);
    });
  }

  function save() {
    if (!preview || !affectedPages.trim() || !description.trim() || !revisionDate) return;
    void run(async () => {
      const next = await createReportRevision(projectId, {
        ...source(), preview_sha256: preview.preview_sha256,
        affected_pages: affectedPages.trim(), description: description.trim(), revision_date: revisionDate,
        ...(datesTested === preview.dates_tested ? {} : { dates_tested: datesTested }),
      });
      if (!mounted.current) return;
      close();
      onChanged(next);
    });
  }

  return <section className="report-word-chapter report-revision-record" aria-label={chapter.title + ' content'}>
    {chapter.blocks.map(block => {
      if (block.kind === 'paragraph') return block.text.trim() ? <p key={block.id}>{block.text}</p> : null;
      const [header, ...rows] = block.rows;
      if (!header) return null;
      const headings = header.every((label, index) =>
        label.replace(/\s/g, '').toLowerCase() === historyHeadings[index]?.replace(/\s/g, '').toLowerCase())
        && header.length === historyHeadings.length ? historyHeadings : header;
      return <div className="report-revision-table" key={block.id}><table>
        <thead><tr>{headings.map((label, index) => <th key={index} scope="col">{label}</th>)}</tr></thead>
        <tbody>{rows.map((row, index) => row.some(value => value.trim()) && <tr key={index}>
          {row.map((value, number) => <td key={number}>{value}</td>)}
        </tr>)}</tbody>
      </table></div>;
    })}
    <button type="button" className="ui-secondary-action" disabled={disabled || busy || !output?.artifact}
      onClick={event => open(event.currentTarget)}>Create revision…</button>
    {trigger && createPortal(<ReportDialog title="Create report revision" focusHeading busy={busy}
      onClose={close} returnFocusTarget={trigger}>
      <form className="report-word-chapter report-revision-form" onSubmit={event => { event.preventDefault(); save(); }}>
        {preview && <>
          <dl className="report-revision-names">
            <dt>Current internal report</dt><dd>{preview.source_file_name}</dd>
            <dt>New internal report</dt><dd>{preview.target_file_name}</dd>
            <dt>Customer report name when converted</dt><dd>{preview.customer_file_name}</dd>
          </dl>
          <p>The current report stays in the project folder.</p>
          <fieldset disabled={busy}>
            <div className="report-revision-fields">
              <label>Affected pages<input value={affectedPages} onChange={event => setAffectedPages(event.target.value)} required /></label>
              <label>Revision date<input type="date" value={revisionDate} onChange={event => setRevisionDate(event.target.value)} required /></label>
            </div>
            <label>Description<textarea rows={2} value={description} onChange={event => setDescription(event.target.value)} required /></label>
            <label>Dates tested<textarea rows={2} value={datesTested} onChange={event => setDatesTested(event.target.value)} /></label>
          </fieldset>
        </>}
        {busy && <p role="status">{preview ? 'Creating report revision…' : 'Checking report revision…'}</p>}
        {error && <p className="report-revision-error" role="alert">{error}</p>}
        <div className="report-workspace-dialog-actions">
          <button type="button" disabled={busy} onClick={close}>Cancel</button>
          {preview && <button type="submit" className="primary-action"
            disabled={busy || disabled || !affectedPages.trim() || !description.trim() || !revisionDate}>
            Create Rev. {preview.next_level}
          </button>}
        </div>
      </form>
    </ReportDialog>, document.body)}
  </section>;
}
