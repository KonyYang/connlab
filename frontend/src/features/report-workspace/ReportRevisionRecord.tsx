import {reportAccess} from './reportAccess';
import {emptyDraft,type ReportDrafts} from './reportDrafts';
import { ActionButton, IconButton } from "../../components/common/Actions";
import { ReportDialog } from './ReportDialog';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { archiveReportRevision, createReportRevision, previewReportRevision, previewReportRevisionArchive,
  type InitialReportRevision, type ReportAuthoringState, type ReportRevisionArchivePreview, type ReportRevisionPreview } from '../../api/reportAuthoring';
import type { ReportChapter } from '../../api/reportChapters';
import './reportRevisionRecord.css';

const recordHeadings = ['revisionlevel', 'affectedpages', 'description', 'revisiondate'];

function localDate() {
  const now = new Date();
  const month = String(now.getMonth() + 1).padStart(2, '0');
  const day = String(now.getDate()).padStart(2, '0');
  return [now.getFullYear(), month, day].join('-');
}

export function ReportRevisionRecord({ drafts, projectId, state, chapter, disabled, canAddRevision, beginOperation, onChanged, onEditingChange }: {
  drafts?:ReportDrafts;
  projectId: string;
  state: ReportAuthoringState;
  chapter: ReportChapter & { initial_revision?: InitialReportRevision; cover_date?: string };
  disabled: boolean;
  canAddRevision: boolean;
  beginOperation: () => (() => void) | null;
  onChanged: (state: ReportAuthoringState) => void;
  onEditingChange: (editing: boolean) => void;
}) {
  const output = state.outputs.at(-1);
  const tables = chapter.blocks.filter(block => block.kind === 'table' && block.rows[0]?.length === recordHeadings.length
    && block.rows[0].every((cell, index) => cell.toLowerCase().replace(/[^a-z]/g, '') === recordHeadings[index]));
  const table = tables.length === 1 ? tables[0] : undefined;
  const history = table?.kind === 'table' ? table.rows.slice(1) : [];
  const initial = drafts && !state.live?.imported_revision && !reportAccess(state.live).locked && chapter.initial_revision?.table_id === table?.id
    ? chapter.initial_revision : undefined;
  const initialRow = initial && history[initial.row_index - 1];
  const wordDescription = initialRow?.[2].trim() ?? '';
  const wordDate = initialRow?.[3].trim() ? initial?.release_date ?? '' : '';
  const missingVersion = !initialRow?.[0].trim();
  const needsDefaults = initial && initialRow && (missingVersion
    || wordDescription !== initial.description || wordDate !== initial.release_date);
  const saved = drafts?.chapter(chapter.id)?.initial;
  const [prefillDismissed, setPrefillDismissed] = useState(false);
  const initialDescription = saved?.description ?? (prefillDismissed ? wordDescription : initial?.description ?? '');
  const initialDate = saved?.date ?? (prefillDismissed ? wordDate : initial?.release_date ?? '');
  const [adding, setAdding] = useState(false);
  const [review, setReview] = useState<ReportRevisionPreview>();
  const [archiveReview, setArchiveReview] = useState<ReportRevisionArchivePreview>();
  const [level, setLevel] = useState('');
  const [description, setDescription] = useState('');
  const [releaseDate, setReleaseDate] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const mounted = useRef(false);
  const focusNewRow = useRef(false);
  const descriptionInput = useRef<HTMLTextAreaElement>(null);
  const addButton = useRef<HTMLButtonElement>(null);
  const archiveTrigger = useRef<HTMLButtonElement>(null);
  const firstSavedRow = history.findIndex(row => row.some(value => value.trim()));
  const archiveCandidate = chapter.archive_revision;
  const editingInitial = !!initial && !adding;
  const addDisabled = disabled || busy || !table || !canAddRevision || !output?.artifact || adding || !!archiveReview;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      onEditingChange(false);
    };
  }, [onEditingChange]);

  useEffect(() => {
    if (!adding || busy || disabled || !focusNewRow.current) return;
    descriptionInput.current?.focus();
    focusNewRow.current = false;
  }, [adding, busy, disabled]);

  useLayoutEffect(() => {
    if (!drafts || !initial || !needsDefaults || disabled || adding || saved || prefillDismissed) return;
    drafts.update({...emptyDraft(state, chapter), initial: {description: initial.description, date: initial.release_date}});
  }, [drafts, initial, needsDefaults, disabled, adding, saved, prefillDismissed, state, chapter]);

  function updateInitial(description: string, date: string) {
    if (!drafts || !initial) return;
    const unchanged = !missingVersion && description === wordDescription && date === wordDate;
    if (unchanged) setPrefillDismissed(true);
    drafts.update({...emptyDraft(state, chapter), initial: {description, date}}, unchanged);
  }

  function undoInitial() {
    if (!drafts) return;
    setPrefillDismissed(true);
    drafts.update(emptyDraft(state, chapter), true);
    requestAnimationFrame(() => descriptionInput.current?.focus());
  }

  function close() {
    setAdding(false);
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
      if (mounted.current) setError(cause instanceof Error ? cause.message : 'Unable to save the report revision.');
    } finally {
      finish();
      if (mounted.current) setBusy(false);
    }
  }

  function reviewArchive(level: string, trigger: HTMLButtonElement) {
    if (!output || addDisabled || state.live?.issued) return;
    archiveTrigger.current = trigger;
    void run(async () => {
      const plan = await previewReportRevisionArchive(projectId, {
        expected_revision: state.revision, output_id: output.output_id, revision_level: level,
      });
      if (!mounted.current) return;
      setArchiveReview(plan);
      onEditingChange(true);
    });
  }

  function closeArchive() {
    setArchiveReview(undefined);
    setError('');
    onEditingChange(false);
  }

  function confirmArchive() {
    if (!archiveReview || !output || !canAddRevision || state.live?.issued) return;
    void run(async () => {
      const next = await archiveReportRevision(projectId, {
        expected_revision: state.revision, output_id: output.output_id,
        revision_level: archiveReview.revision_level, preview_sha256: archiveReview.preview_sha256,
      });
      if (!mounted.current) return;
      closeArchive();
      onChanged(next);
    });
  }

  function add() {
    if (!output || addDisabled) return;
    void run(async () => {
      focusNewRow.current = true;
      setAdding(true);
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

  const coverDate = chapter.cover_date;
  const showDefault = /^(initial draft(\s*[-–—]\s*not released)?|draft|temporary version|临时版|草稿)$/i.test(initialDescription.trim());
  const validLevel = /^[A-Za-z]+$/.test(level.trim());
  const invalidLevel = !!level.trim() && !validLevel;
  const canSave = validLevel && !!description.trim() && !!releaseDate;

  async function nextRevision(source: {expected_revision: number; output_id: string}) {
    const chosenLevel = level.trim().toUpperCase();
    const target = {...source, revision_level: chosenLevel};
    const preview = review?.next_level === chosenLevel ? review : await previewReportRevision(projectId, target);
    return {...target,preview_sha256:preview.preview_sha256,affected_pages:'All'};
  }
  function save() {
    if (!output || !adding || !canSave) return;
    const source = {expected_revision: state.revision, output_id: output.output_id};
    void run(async () => {
      const target = await nextRevision(source);
      if (!mounted.current) return;
      const next = await createReportRevision(projectId, {...target, description: description.trim(), revision_date: releaseDate});
      if (!mounted.current) return;
      close();
      onChanged(next);
    });
  }

  const newRow = adding && <tr aria-label="New revision">
    <td><input aria-label="Version" value={level} onChange={event => setLevel(event.target.value)}
      autoComplete="off" aria-invalid={invalidLevel || undefined} disabled={busy || disabled} required /></td>
    <td><textarea ref={descriptionInput} aria-label="Change description" value={description} onChange={event => setDescription(event.target.value)}
      rows={2} maxLength={2000} disabled={busy || disabled} required /></td>
    <td><input aria-label="Release date" type="date" value={releaseDate} onChange={event => setReleaseDate(event.target.value)}
      disabled={busy || disabled} required /></td>
    <td><IconButton icon="trash" variant="quiet" label="Remove new revision" disabled={busy || disabled} onClick={() => {
      close();
      requestAnimationFrame(() => addButton.current?.focus());
    }} /></td>
  </tr>;

  return <section className="report-word-chapter report-revision-record" aria-label={chapter.title + ' content'}>
    <form onSubmit={event => {event.preventDefault(); save();}}>
      {!table ? <p>Check the revision record table in the current Word report.</p> :
        <div className="report-revision-table"><table aria-label="Revision record">
          <thead><tr><th scope="col">Version</th><th scope="col">Change description</th><th scope="col">Release date</th>
            <th scope="col" aria-label="Revision actions" /></tr></thead>
          <tbody>
            {history.map((row, index) => editingInitial && index + 1 === initial?.row_index ?
              <tr key={index} aria-label="Initial revision">
                <td>A</td>
                <td><textarea ref={descriptionInput} aria-label="Change description" value={initialDescription} rows={2} maxLength={2000}
                  disabled={disabled} onChange={event => updateInitial(event.target.value, initialDate)} />
                  {row[1]?.trim() && !/^all$/i.test(row[1].trim()) && <small> · Pages {row[1]}</small>}</td>
                <td><input aria-label="Release date" type="date" value={initialDate}
                  disabled={disabled} onChange={event => updateInitial(initialDescription, event.target.value)} /></td>
                <td />
              </tr>
              : row.some(value => value.trim()) && <tr key={index}><td>{row[0]}</td><td>{row[2]}{row[1]?.trim() && !/^all$/i.test(row[1].trim()) &&
                <small> · Pages {row[1]}</small>}</td><td>{row[3]}</td><td>
                  {index > firstSavedRow && <IconButton icon="trash" variant="quiet" label={'Remove revision ' + row[0]}
                    disabled={addDisabled || !!state.live?.issued || archiveCandidate?.table_id !== table.id
                      || archiveCandidate.row_index !== index + 1}
                    onClick={event => {
                      if (archiveCandidate?.row_index === index + 1) reviewArchive(archiveCandidate.revision_level, event.currentTarget);
                    }} />}
                </td></tr>)}
            {newRow}
          </tbody>
        </table></div>}
      {editingInitial && (saved || showDefault || (coverDate && initialDate !== coverDate)) &&
        <div className="report-revision-actions">
          {saved && <span>Save report includes this record.</span>}
          {showDefault && <ActionButton type="button" size="compact" icon="edit" disabled={disabled}
            onClick={() => updateInitial('Original Release', initialDate)}>Use Original Release</ActionButton>}
          {coverDate && initialDate !== coverDate && <ActionButton type="button" size="compact" icon="edit" disabled={disabled}
            onClick={() => updateInitial(initialDescription, coverDate)}>Use report date · {coverDate}</ActionButton>}
        </div>}
      {adding && <>
        {review && level.trim().toUpperCase() === review.next_level &&
          <p className="report-revision-path">{state.live?.internal?'New internal revision':'New copy'} · {review.target_file_name}</p>}
        {busy && <p role="status">{level ? 'Saving revision record…' : 'Loading revision defaults…'}</p>}
        {invalidLevel && <p role="status">Enter a version using letters, such as B.</p>}
      </>}
      {error && !archiveReview && <p className="report-revision-error" role="alert">{error}</p>}
      <div className="report-revision-actions">
        <ActionButton icon="new-project" size="compact" ref={addButton} type="button"
          disabled={addDisabled} onClick={add}>Add revision</ActionButton>
        {editingInitial && saved && <ActionButton variant="quiet" size="compact" icon="undo" type="button"
          disabled={disabled} onClick={undoInitial}>Undo row</ActionButton>}
        {adding && <ActionButton icon="save" variant="primary" type="submit" disabled={disabled || busy || !canSave}>
          Save new version
        </ActionButton>}
      </div>
    </form>
    {archiveReview && <ReportDialog title={'Archive revision ' + archiveReview.revision_level + '?'}
      compact busy={busy} onClose={closeArchive} returnFocusTarget={archiveTrigger.current}>
      {archiveReview.internal || state.live?.internal
        ? <p>Archive this draft and return to <strong>{archiveReview.prior_file_name}</strong>. Generated Word files stay unchanged.</p>
        : <p>The following files will move to History/Report. The current report will return to <strong>{archiveReview.prior_file_name}</strong>.</p>}
      <ul>{archiveReview.files.map(file => <li key={file}>{file}</li>)}</ul>
      {error && <p className="report-revision-error" role="alert">{error}</p>}
      <div className="report-revision-actions">
        <ActionButton type="button" disabled={busy} onClick={closeArchive}>Cancel</ActionButton>
        <ActionButton type="button" variant="risk" icon="trash" disabled={busy || disabled || !canAddRevision}
          onClick={confirmArchive}>Archive and switch back</ActionButton>
      </div>
    </ReportDialog>}
  </section>;
}
