import { useEffect, useRef, useState } from 'react';
import { createReportRevision, previewReportRevision, type ReportAuthoringState, type ReportRevisionPreview } from '../../api/reportAuthoring';
import type { ReportChapter } from '../../api/reportChapters';
import './reportRevisionRecord.css';

const recordHeadings = ['revisionlevel', 'affectedpages', 'description', 'revisiondate'];

function localDate() {
  const now = new Date();
  const month = String(now.getMonth() + 1).padStart(2, '0');
  const day = String(now.getDate()).padStart(2, '0');
  return [now.getFullYear(), month, day].join('-');
}

export function ReportRevisionRecord({ projectId, state, chapter, disabled, beginOperation, onChanged, onEditingChange }: {
  projectId: string;
  state: ReportAuthoringState;
  chapter: ReportChapter;
  disabled: boolean;
  beginOperation: () => (() => void) | null;
  onChanged: (state: ReportAuthoringState) => void;
  onEditingChange: (editing: boolean) => void;
}) {
  const output = state.outputs.at(-1);
  const tables = chapter.blocks.filter(block => block.kind === 'table' && block.rows[0]?.length === recordHeadings.length
    && block.rows[0].every((cell, index) => cell.toLowerCase().replace(/[^a-z]/g, '') === recordHeadings[index]));
  const table = tables.length === 1 ? tables[0] : undefined;
  const history = table?.kind === 'table' ? table.rows.slice(1).filter(row => row.some(value => value.trim())) : [];
  const [editing, setEditing] = useState(false);
  const [review, setReview] = useState<ReportRevisionPreview>();
  const [level, setLevel] = useState('');
  const [description, setDescription] = useState('');
  const [releaseDate, setReleaseDate] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const mounted = useRef(false);
  const focusNewRow = useRef(false);
  const descriptionInput = useRef<HTMLTextAreaElement>(null);
  const addButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      onEditingChange(false);
    };
  }, [onEditingChange]);

  useEffect(() => {
    if (!editing || busy || disabled || !focusNewRow.current) return;
    descriptionInput.current?.focus();
    focusNewRow.current = false;
  }, [editing, busy, disabled]);

  function close() {
    setEditing(false);
    setError('');
    onEditingChange(false);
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

  function add() {
    if (!output) return;
    void run(async () => {
      focusNewRow.current = true;
      setEditing(true);
      onEditingChange(true);
      setReview(undefined);
      setLevel('');
      setDescription('');
      setReleaseDate(localDate());
      const preview = await previewReportRevision(projectId, {expected_revision: state.revision, output_id: output.output_id});
      if (!mounted.current) return;
      setReview(preview);
      setLevel(preview.next_level);
    });
  }

  const validLevel = /^[A-Za-z]+$/.test(level.trim());
  const invalidLevel = !!level.trim() && !validLevel;
  const canSave = validLevel && !!description.trim() && !!releaseDate;
  function save() {
    if (!output || !canSave) return;
    const chosenLevel = level.trim().toUpperCase();
    const source = {expected_revision: state.revision, output_id: output.output_id, revision_level: chosenLevel};
    void run(async () => {
      const preview = review?.next_level === chosenLevel ? review : await previewReportRevision(projectId, source);
      if (!mounted.current) return;
      const next = await createReportRevision(projectId, {
        ...source, preview_sha256: preview.preview_sha256, affected_pages: 'All',
        description: description.trim(), revision_date: releaseDate,
      });
      if (!mounted.current) return;
      close();
      onChanged(next);
    });
  }

  return <section className="report-word-chapter report-revision-record" aria-label={chapter.title + ' content'}>
    {!table ? <p>Check the revision record table in the current Word report.</p> :
      <form onSubmit={event => {event.preventDefault(); save();}}>
        <div className="report-revision-table"><table aria-label="Revision record">
          <thead><tr><th scope="col">Version</th><th scope="col">Change description</th><th scope="col">Release date</th></tr></thead>
          <tbody>
            {history.map((row, index) => <tr key={index}><td>{row[0]}</td><td>{row[2]}</td><td>{row[3]}</td></tr>)}
            {editing && <tr aria-label="New revision">
              <td><input aria-label="Version" value={level} onChange={event => setLevel(event.target.value)}
                autoComplete="off" aria-invalid={invalidLevel || undefined} disabled={busy || disabled} required /></td>
              <td><textarea ref={descriptionInput} aria-label="Change description" value={description} onChange={event => setDescription(event.target.value)}
                rows={2} maxLength={2000} disabled={busy || disabled} required /></td>
              <td><input aria-label="Release date" type="date" value={releaseDate} onChange={event => setReleaseDate(event.target.value)}
                disabled={busy || disabled} required /></td>
            </tr>}
          </tbody>
        </table></div>
        {editing ? <>
          {busy && <p role="status">{level ? 'Saving new version…' : 'Loading revision defaults…'}</p>}
          {invalidLevel && <p role="status">Enter a version using letters, such as B.</p>}
          {error && <p className="report-revision-error" role="alert">{error}</p>}
          <div className="report-revision-actions">
            <button type="submit" className="ui-primary-action" disabled={disabled || busy || !canSave}>Save new version</button>
            <button type="button" className="ui-secondary-action" disabled={busy} onClick={() => {
              close();
              requestAnimationFrame(() => addButton.current?.focus());
            }}>Cancel</button>
          </div>
        </> : <button ref={addButton} type="button" className="ui-secondary-action" disabled={disabled || busy || !output?.artifact}
          onClick={add}>Add revision</button>}
      </form>}
  </section>;
}
