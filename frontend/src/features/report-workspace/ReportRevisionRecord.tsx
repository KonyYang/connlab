import {reportAccess} from './reportAccess';
import {emptyDraft,type ReportDrafts} from './reportDrafts';
import { ActionButton } from "../../components/common/Actions";
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createReportRevision, previewReportRevision, saveInitialReportRevision,
  type InitialReportRevision, type ReportAuthoringState, type ReportRevisionPreview } from '../../api/reportAuthoring';
import type { ReportChapter } from '../../api/reportChapters';
import './reportRevisionRecord.css';

const recordHeadings = ['revisionlevel', 'affectedpages', 'description', 'revisiondate'];
type EditingMode = 'initial' | 'successor';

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
  const initial = !reportAccess(state.live).locked && chapter.initial_revision?.table_id === table?.id
    ? chapter.initial_revision : undefined;
  const initialRow = initial && history[initial.row_index - 1];
  const needsDefaults = initial && initialRow && (!initialRow[0].trim()
    || initialRow[2].trim() !== initial.description
    || (!initialRow[3].trim() && !!initial.release_date));
  const saved=drafts?.chapter(chapter.id)?.initial;
  const prefillPending = useRef(!saved);
  const [editing, setEditing] = useState<EditingMode|undefined>(saved && initial?'initial':undefined);
  const editingInitial = editing === 'initial';
  const [review, setReview] = useState<ReportRevisionPreview>();
  const [level, setLevel] = useState('');
  const [description, setDescription] = useState(saved?.description ?? '');
  const [releaseDate, setReleaseDate] = useState(saved?.date ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const mounted = useRef(false);
  const focusNewRow = useRef(false);
  const descriptionInput = useRef<HTMLTextAreaElement>(null);
  const addButton = useRef<HTMLButtonElement>(null);
  const editInitialButton = useRef<HTMLButtonElement>(null);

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

  useLayoutEffect(() => {
    if (!prefillPending.current || !drafts || !initial || !needsDefaults || disabled || editing) return;
    prefillPending.current = false;
    setEditing('initial');
    setDescription(initial.description);
    setReleaseDate(initial.release_date);
  }, [drafts, initial, needsDefaults, disabled, editing]);

  function close() {
    setEditing(undefined);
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

  function startEditing(mode: EditingMode, version: string, change: string, date: string) {
    focusNewRow.current = true;
    setEditing(mode);
    onEditingChange(!drafts || mode==='successor');
    setReview(undefined);
    setError('');
    setLevel(version);
    setDescription(change);
    setReleaseDate(date);
  }

  function editInitial() {
    if (!initial || disabled || busy) return;
    prefillPending.current = false;
    startEditing('initial', 'A', initial.description, initial.release_date);
  }

  function add() {
    if (!output) return;
    void run(async () => {
      startEditing('successor', '', '', localDate());
      const preview = await previewReportRevision(projectId, {expected_revision: state.revision, output_id: output.output_id});
      if (!mounted.current) return;
      setReview(preview);
      setLevel(preview.next_level);
    });
  }

  const coverDate = chapter.cover_date;
  const showDefault = editingInitial && /^(initial draft(\s*[-–—]\s*not released)?|draft|temporary version|临时版|草稿)$/i.test(description.trim());
  const validLevel = /^[A-Za-z]+$/.test(level.trim());
  const invalidLevel = !editingInitial && !!level.trim() && !validLevel;
  const canSave = (editingInitial ? !!initial : validLevel) && !!description.trim() && !!releaseDate;
  useLayoutEffect(()=>{
    if (!drafts || !editingInitial || !initial) return;
    // Keep suggested and typed values in the draft until Save report.
    drafts.update({...emptyDraft(state,chapter),initial:{description,date:releaseDate}});
  },[drafts,editingInitial,description,releaseDate]);

  async function nextRevision(source: {expected_revision: number; output_id: string}) {
    const chosenLevel = level.trim().toUpperCase();
    const target = {...source, revision_level: chosenLevel};
    const preview = review?.next_level === chosenLevel ? review : await previewReportRevision(projectId, target);
    return {...target,preview_sha256:preview.preview_sha256,affected_pages:'All'};
  }
  async function saveNewVersion(source: {expected_revision: number; output_id: string}, values: {
    description: string; revision_date: string;
  }) {
    const target=await nextRevision(source);
    if (!mounted.current) return;
    return createReportRevision(projectId, {...target,...values});
  }

  function save() {
    if ((editingInitial && drafts) || !output || !editing || !canSave || (editingInitial && !initial)) return;
    const source = {expected_revision: state.revision, output_id: output.output_id};
    const values = {description: description.trim(), revision_date: releaseDate};
    void run(async () => {
      const next = editingInitial
        ? await saveInitialReportRevision(projectId, {...source, ...values})
        : await saveNewVersion(source, values);
      if (!mounted.current || !next) return;
      close();
      onChanged(next);
    });
  }

  const editorRow = editing && <tr key="editing" aria-label={editingInitial ? 'Initial revision' : 'New revision'}>
    <td>{editingInitial ? 'A' : <input aria-label="Version" value={level} onChange={event => setLevel(event.target.value)}
      autoComplete="off" aria-invalid={invalidLevel || undefined} disabled={busy || disabled} required />}</td>
    <td><textarea ref={descriptionInput} aria-label="Change description" value={description} onChange={event => setDescription(event.target.value)}
      rows={2} maxLength={2000} disabled={busy || disabled} required /></td>
    <td><input aria-label="Release date" type="date" value={releaseDate} onChange={event => setReleaseDate(event.target.value)}
      disabled={busy || disabled} required /></td>
  </tr>;

  return <section className="report-word-chapter report-revision-record" aria-label={chapter.title + ' content'}>
    {!table ? <p>Check the revision record table in the current Word report.</p> :
      <form onSubmit={event => {event.preventDefault(); save();}}>
        <div className="report-revision-table"><table aria-label="Revision record">
          <thead><tr><th scope="col">Version</th><th scope="col">Change description</th><th scope="col">Release date</th></tr></thead>
          <tbody>
            {history.map((row, index) => editingInitial && index + 1 === initial?.row_index ? editorRow
              : row.some(value => value.trim()) && <tr key={index}><td>{row[0]}</td><td>{row[2]}{row[1]?.trim() && !/^all$/i.test(row[1].trim()) &&
                <small> · Pages {row[1]}</small>}</td><td>{row[3]}</td></tr>)}
            {editing === 'successor' && editorRow}
          </tbody>
        </table></div>
        {editing ? <>
          {editingInitial && !busy && <div className="report-revision-actions">
            <span>{drafts ? 'Save report includes this record.' : 'Updates Chapter 8 only. Release review is separate.'}</span>
            {showDefault && <ActionButton type="button" size="compact" icon="edit" disabled={disabled}
              onClick={() => setDescription('Original Release')}>Use Original Release</ActionButton>}
            {coverDate && releaseDate !== coverDate && <ActionButton type="button" size="compact" icon="edit" disabled={disabled}
              onClick={() => setReleaseDate(coverDate)}>Use report date · {coverDate}</ActionButton>}
          </div>}
          {review && !editingInitial && level.trim().toUpperCase() === review.next_level &&
            <p className="report-revision-path">New copy · {review.target_file_name}</p>}
          {busy && <p role="status">{level ? 'Saving revision record…' : 'Loading revision defaults…'}</p>}
          {invalidLevel && <p role="status">Enter a version using letters, such as B.</p>}
          {error && <p className="report-revision-error" role="alert">{error}</p>}
          <div className="report-revision-actions">
            {(!drafts || !editingInitial) && <ActionButton icon="save" variant="primary" type="submit" disabled={disabled || busy || !canSave}>
              {editingInitial ? 'Save initial record' : 'Save new version'}
            </ActionButton>}
            <ActionButton type="button" disabled={busy || disabled} onClick={() => {
              const trigger = editingInitial ? editInitialButton : addButton;
              if (drafts && editingInitial) drafts.update(emptyDraft(state,chapter),true);
              close();
              requestAnimationFrame(() => trigger.current?.focus());
            }}>Cancel</ActionButton>
          </div>
        </> : <div className="report-revision-actions">
          {initial && <ActionButton icon="edit" size="compact" ref={editInitialButton} type="button" disabled={disabled || busy}
            onClick={editInitial}>Edit initial record</ActionButton>}
          {canAddRevision && <ActionButton icon="new-project" size="compact" ref={addButton} type="button"
            disabled={disabled || busy || !output?.artifact} onClick={add}>Add revision</ActionButton>}
        </div>}
      </form>}
  </section>;
}
