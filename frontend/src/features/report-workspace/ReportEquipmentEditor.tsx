import { ActionBar, ActionButton, IconButton } from "../../components/common/Actions";
import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { getReportEquipmentSeed, inspectReportEquipmentIds, updateWorkingCopyEquipment, type EquipmentReview, type ReportAuthoringState } from '../../api/reportAuthoring';
import type { ReportChapter } from '../../api/reportChapters';
import {usePreviewReader} from './previewInputs';
import { savedChapter } from './reportWorkspaceModel';
import type {PreviewChapter} from '../../api/reportPreview';
import { runtimeLocalStorage as storage } from '../../runtimeEnvironment';
import './reportEquipmentEditor.css';

type Props = {
  unified?:boolean;
  projectId: string;
  state: ReportAuthoringState;
  chapter?: ReportChapter;
  readOnly?: boolean;
  disabled: boolean;
  onChanged: (state: ReportAuthoringState) => void;
  beginOperation: () => (() => void) | null;
  onDirtyChange: (dirty: boolean, retained?: boolean, rawDraft?: string | null) => void;
};

const columns = ['Item', 'Manufacturer', 'ID Number', 'Last Cal.', 'Cal. Due'] as const;
const fieldNames = ['item', 'manufacturer', null, 'last_calibration', 'calibration_due'] as const;
type Row = { key: string; id: string };
type Draft = { target: string; rows: Row[]; edited: boolean; catalog?:string; replace?:boolean; include?:boolean };
export type EquipmentDraftCapture = { target: string; rows: Row[]; key: string; raw: string };
type Seed = EquipmentReview & { target: string; error?: string };

function newRow(id: string): Row {
  return { key: 'added-' + (crypto.randomUUID?.() ?? Math.random()), id };
}

function canonicalId(value: string): string | null {
  const match = /^(?:DG-)?([QL]-[0-9]{4})$/i.exec(value.normalize('NFKC').trim());
  return match ? 'DG-' + match[1].toUpperCase() : null;
}

function normalizedSelection(values: string[]) {
  return values.map(value => canonicalId(value) ?? value.normalize('NFKC').trim().toUpperCase()).filter(Boolean);
}

function uniqueImportedIds(values: string[]) {
  return [...new Set(values.map(canonicalId).filter((id): id is string => id !== null))];
}

function sameIds(left: string[], right: string[]) {
  return left.length === right.length && left.every((id, index) => id === right[index]);
}

export function confirmEquipmentReplacement(existingIds: string[], incomingIds: string[]): boolean {
  const existing = normalizedSelection(existingIds);
  const incoming = uniqueImportedIds(incomingIds);
  return !!incoming.length && (!existing.length || sameIds(existing, incoming) ||
    window.confirm(`Replace the ${existing.length} current equipment IDs with ${incoming.length} imported equipment IDs?`));
}

function draftKey(projectId: string) {
  return 'report-equipment:' + encodeURIComponent(projectId);
}

function draftTarget(state: ReportAuthoringState) {
  const output = state.outputs.at(-1);
  return output?.artifact?.sha256 ? JSON.stringify([output.output_id, output.artifact.sha256]) : '';
}

function equipmentTable(chapter?: ReportChapter) {
  const tables = chapter?.blocks.filter(block => block.kind === 'table' && block.rows[0]?.length === columns.length &&
    columns.every((heading, index) => block.rows[0][index].normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase() === heading.toLowerCase()));
  return tables?.length === 1 && tables[0].kind === 'table' ? tables[0] : undefined;
}

function latestEquipmentRevision(state: ReportAuthoringState) {
  const outputs = new Map(state.outputs.map(item => [item.output_id, item]));
  let output = state.outputs.at(-1);
  while (output) {
    const evidence = output.evidence;
    const restored = evidence && 'restored_output_id' in evidence ? evidence.restored_output_id : undefined;
    if (typeof restored !== 'string') {
      if (output.operation === 'equipment_update' || output.operation === 'prepare_base'
          || savedChapter(output, 7)) return output;
    }
    const parent = typeof restored === 'string' ? restored : output.parent_output_id;
    if (!parent) break;
    outputs.delete(output.output_id);
    output = outputs.get(parent);
  }
  return undefined;
}

export function hasImportedEquipmentToUpdate(state: ReportAuthoringState) {
  const output = latestEquipmentRevision(state);
  return output?.operation === 'prepare_base' && !savedChapter(output, 7) && !!output.evidence?.equipment_seed_ids?.length;
}

function readDraft(key: string): { value: Draft | null; raw: string | null } {
  try {
    const raw = storage.getItem(key);
    const value: Draft | null = raw ? JSON.parse(raw) : null;
    if (value && typeof value.target === 'string' && Array.isArray(value.rows) &&
        value.rows.every(row => typeof row?.key === 'string' && typeof row.id === 'string') &&
        new Set(value.rows.map(row => row.key)).size === value.rows.length) return { value: { ...value, edited: true }, raw };
  } catch { /* A saved draft may be unavailable in this browser. */ }
  return { value: null, raw: null };
}

export function readEquipmentDraftForTemplate(projectId: string, state: ReportAuthoringState): EquipmentDraftCapture | null {
  const key = draftKey(projectId);
  const target = draftTarget(state);
  const { value, raw } = readDraft(key);
  return target && value?.target === target && raw ? { target, rows: value.rows, key, raw } : null;
}

export function retainedEquipmentPreview(state:ReportAuthoringState):PreviewChapter|undefined {
  const retained=readEquipmentDraftForTemplate(state.project_id,state);
  if (!retained) return;
  const ids=normalizedSelection(retained.rows.map(row=>row.id));
  const stored:Draft=JSON.parse(retained.raw);
  if (ids.some(id=>!canonicalId(id)) || new Set(ids).size!==ids.length ||
      retained.rows.some(row=>row.key.startsWith('word-') && !row.id.trim())) {
    return {kind:'equipment',state:'missing',request:{expected_revision:state.revision,
      expected_sha256:state.outputs.at(-1)?.artifact?.sha256,report_ids:ids}};
  }
  return {kind:'equipment',request:{expected_revision:state.revision,
    expected_sha256:state.outputs.at(-1)?.artifact?.sha256,report_ids:ids,
    catalog_sha256:stored.catalog,replace_reviewed:!!stored.replace}};
}

export function finishEquipmentDraftImport(
  projectId: string, capture: EquipmentDraftCapture | null, next: ReportAuthoringState, replace: boolean,
): void {
  const key = draftKey(projectId);
  const target = draftTarget(next);
  if (!capture || capture.key !== key || !target) return;
  try {
    if (storage.getItem(key) !== capture.raw) return;
    if (replace) storage.removeItem(key);
    else if (target !== capture.target) storage.setItem(key, JSON.stringify({ target, rows: capture.rows, edited: true }));
  } catch { /* Keep using the prior equipment draft if browser storage is unavailable. */ }
}

function issueForId(row: Row, repeated: Set<string>, existing: boolean) {
  if (!row.id.trim()) return existing ? 'Enter an equipment ID or remove this row.' : '';
  const id = canonicalId(row.id);
  if (!id) return 'Use an equipment ID such as DG-Q-0913 or DG-L-0002.';
  return repeated.has(id) ? 'This equipment ID is already on the list.' : '';
}

function errorText(error: unknown, fallback: string) {
  return error instanceof Error && error.message ? error.message : fallback;
}

function CellIssue({ message, children }: { message: string; children: ReactNode }) {
  const tip = useId();
  const anchor = useRef<HTMLButtonElement>(null);
  const [position, setPosition] = useState<{ left: number; top: number; above: boolean }>();
  function show() {
    const rect = anchor.current?.getBoundingClientRect();
    if (!message || !rect) return;
    const above = rect.bottom > window.innerHeight - 104;
    const width = Math.min(256, window.innerWidth - 16);
    setPosition({
      left: Math.max(8, Math.min(rect.right - width, window.innerWidth - width - 8)),
      top: above ? rect.top - 6 : rect.bottom + 6,
      above,
    });
  }
  useEffect(() => {
    if (!position) return;
    const hide = () => setPosition(undefined);
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !anchor.current?.parentElement?.contains(event.target)) hide();
    };
    window.addEventListener('scroll', hide, true);
    window.addEventListener('resize', hide);
    window.addEventListener('pointerdown', outside);
    return () => {
      window.removeEventListener('scroll', hide, true);
      window.removeEventListener('resize', hide);
      window.removeEventListener('pointerdown', outside);
    };
  }, [position]);
  return <span className={message ? 'report-equipment-flagged' : undefined} onMouseEnter={show}
    onMouseLeave={() => { if (document.activeElement !== anchor.current) setPosition(undefined); }}>
    {children}
    {message && <button type="button" ref={anchor} className="report-equipment-issue"
      aria-label={message} aria-describedby={position ? tip : undefined} onFocus={show} onClick={show}
      onBlur={() => setPosition(undefined)} onKeyDown={event => {
        if (event.key === 'Escape') setPosition(undefined);
      }}>!</button>}
    {message && position && createPortal(<span id={tip} role="tooltip" className="report-equipment-tooltip"
      style={{ left: position.left, top: position.top, transform: position.above ? 'translateY(-100%)' : undefined }}>
      {message}
    </span>, document.body)}
  </span>;
}

export function ReportEquipmentEditor({
  unified,
  projectId, state, chapter, readOnly = false, disabled, onChanged, beginOperation, onDirtyChange,
}: Props) {
  const output = state.outputs.at(-1);
  const sha256 = output?.artifact?.sha256;
  const target = draftTarget(state);
  const key = draftKey(projectId);
  const table = equipmentTable(chapter);
  const original = (table?.rows.slice(1) ?? []).filter(cells => cells.some(text => text.trim()));
  const sourceRows = original.map((cells, index) => ({ key: 'word-' + index, id: cells[2] ?? '' }));
  const [saved] = useState(() => readDraft(key));
  const [draft, setDraft] = useState(saved.value);
  const lastWritten = useRef(saved.raw);
  const [retained, setRetained] = useState(!!saved.raw);
  const [seed, setSeed] = useState<Seed>();
  const [retry, setRetry] = useState(0);
  const [reviewTarget, setReviewTarget] = useState(saved.value?.replace?saved.value.target:'');
  const [replaceReviewed, setReplaceReviewed] = useState(!!saved.value?.replace);
  const [busy, setBusy] = useState<'import' | 'update'>();
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const request = useRef(false);
  const picker = useRef<HTMLInputElement>(null);
  const inputRefs = useRef(new Map<string, HTMLInputElement>());
  const pendingFocus = useRef<string | undefined>(undefined);
  const active = useRef(false);
  const currentTarget = useRef(target);
  currentTarget.current = target;
  const dirtyCallback = useRef(onDirtyChange);
  dirtyCallback.current = onDirtyChange;
  const needsSeed = !!table && !original.length && !!target && !readOnly;
  const reviewing = needsSeed || (!!target && reviewTarget === target && !readOnly);
  const availableSeed = seed?.target === target ? seed : undefined;
  const baseline = original.length ? sourceRows : (availableSeed?.ids ?? []).map((id, index) => ({ key: 'seed-' + index, id }));
  const stale = !!draft?.edited && draft.target !== target;
  const rows = draft && (stale || draft.target === target) ? draft.rows : baseline;
  const ids = rows.map(row => canonicalId(row.id));
  const seen = new Set<string>();
  const repeated = new Set<string>();
  for (const id of ids) {
    if (!id) continue;
    if (seen.has(id)) repeated.add(id);
    seen.add(id);
  }
  const existingKeys = new Set(sourceRows.map(row => row.key));
  const errors = rows.map(row => issueForId(row, repeated, existingKeys.has(row.key)));
  const selection = (items: Row[]) => items.filter(row => row.id.trim() || existingKeys.has(row.key)).map(row => row.id.trim());
  const changed = (items: Row[]) => JSON.stringify(selection(items)) !== JSON.stringify(selection(baseline));
  const dirty = stale || !!draft && (changed(rows) || !!draft.include || !!draft.replace);
  const locked = disabled || readOnly || !!busy || !table || !target || (reviewing && !availableSeed);
  const equipmentRevision = latestEquipmentRevision(state);
  const statistics = equipmentRevision?.evidence?.statistics;
  const asId = (value: string) => canonicalId(value) ?? value.trim();
  const wordRows = sourceRows.map((row, index) => ({ ...row, cells: original[index] }));
  const byKey = new Map(wordRows.map(row => [row.key, row]));
  const byId = new Map(wordRows.filter(row => !!row.id.trim()).map(row => [asId(row.id), row.cells]));
  const unmatched = new Set(statistics?.unmatched.map(asId));
  const incomplete = new Set(statistics?.incomplete.map(asId));
  const expired = new Set(statistics?.expired.map(asId));
  const canUpdate = !locked && !stale && !errors.some(Boolean) && (ids.some(Boolean) || !!baseline.length);
  const registry = new Map([...(availableSeed?.selected ?? []), ...(availableSeed?.candidates ?? [])]
    .map(item => [item.id, item]));
  const included = new Set([...seen].map(id => registry.get(id)?.category).filter(Boolean));
  const candidates = availableSeed?.candidates?.filter(item => !seen.has(item.id)) ?? [];
  const suggested = candidates.filter(item => !item.notice && !included.has(item.category)
    && candidates.filter(entry => entry.category === item.category).length === 1);
  const choices = candidates.filter(item => !suggested.includes(item));
  const changes = availableSeed?.changes?.filter(item => seen.has(item.id)) ?? [];
  const canReplace = changes.some(item => item.can_replace);
  usePreviewReader('chapter',()=>{
    if (!dirty && !(canReplace && replaceReviewed)) return;
    if (readDraft(key).raw!==lastWritten.current) throw new Error('The equipment draft changed in another window. Review Chapter 7.');
    if (stale || errors.some(Boolean) || !sha256) return {kind:'equipment',state:stale?'stale':'missing',
      request:{expected_revision:state.revision,expected_sha256:sha256 || '',report_ids:selection(rows)}};
    if (unified && retained) return retainedEquipmentPreview(state);
    return {kind:'equipment',request:{expected_revision:state.revision,expected_sha256:sha256,
      report_ids:ids.filter(Boolean),catalog_sha256:availableSeed?.catalog_sha256,
      replace_reviewed:canReplace && replaceReviewed}};
  },[draft,availableSeed,replaceReviewed,dirty,stale]);

  function checkEquipment() {
    setError('');
    setNotice('');
    if (unified && draft?.replace) edit(rows);
    setReplaceReviewed(false);
    setSeed(undefined);
    setReviewTarget(target);
    setRetry(value => value + 1);
  }

  useEffect(() => {
    if (!reviewing) return;
    let alive = true;
    if (!unified) setReplaceReviewed(false);
    getReportEquipmentSeed(projectId, state.revision).then(
      result => { if (alive) setSeed({ ...result, target }); },
      reason => {
        if (alive) setSeed({ target, ids: [], error: errorText(reason, 'Unable to read equipment IDs for this report.') });
      },
    );
    return () => { alive = false; };
  }, [reviewing, projectId, state.revision, target, retry]);

  useLayoutEffect(() => { dirtyCallback.current(dirty, retained, lastWritten.current); }, [dirty, retained, draft]);
  useLayoutEffect(() => {
    active.current = true;
    return () => { active.current = false; dirtyCallback.current(false); };
  }, []);
  useLayoutEffect(() => {
    if (!pendingFocus.current) return;
    inputRefs.current.get(pendingFocus.current)?.focus();
    pendingFocus.current = undefined;
  }, [rows]);

  function clearStored() {
    try {
      if (lastWritten.current !== null && storage.getItem(key) === lastWritten.current) storage.removeItem(key);
    } catch { /* The on-screen draft remains usable if browser storage is unavailable. */ }
    lastWritten.current = null;
    setRetained(false);
  }

  function edit(next:Row[],include=false,replace=false) {
    setReplaceReviewed(replace);
    const snapshot:Draft={target,rows:next,edited:changed(next) || include || replace,
      ...(unified?{include,replace,catalog:availableSeed?.catalog_sha256}:{})};
    setDraft(snapshot);
    setError('');
    setNotice('');
    if (!snapshot.edited) {
      clearStored();
      return;
    }
    try {
      const raw = JSON.stringify(snapshot);
      if (readDraft(key).raw!==lastWritten.current) throw new Error('Equipment draft changed in another window.');
      storage.setItem(key, raw);
      if (storage.getItem(key) !== raw) throw new Error('Storage unavailable');
      lastWritten.current = raw;
      setRetained(true);
    } catch { setRetained(false); }
  }

  function append(values: string[], removeEmptyKey?: string) {
    const next = rows.filter(row => row.key !== removeEmptyKey);
    const present = new Set(next.map(row => asId(row.id)));
    for (const value of values) {
      const id = asId(value);
      if (!id || present.has(id)) continue;
      present.add(id);
      next.push(newRow(id));
    }
    edit(next);
  }

  function add() {
    const last = rows.at(-1);
    if (last && !last.id.trim() && !existingKeys.has(last.key)) {
      inputRefs.current.get(last.key)?.focus();
      return;
    }
    const added = newRow('');
    pendingFocus.current = added.key;
    edit([...rows, added]);
  }

  function discard() {
    clearStored();
    setDraft(null);
    setError('');
    setNotice('');
  }

  async function importIds(file: File) {
    if (locked || stale || request.current) return;
    const release = beginOperation();
    if (!release) return;
    request.current = true;
    setBusy('import');
    setError('');
    setNotice('');
    try {
      const result = await inspectReportEquipmentIds(projectId, file);
      if (!active.current || currentTarget.current !== target) return;
      const incoming = uniqueImportedIds(result.ids);
      if (!incoming.length) throw new Error('EquipmentID.docx contains no valid equipment IDs.');
      const existing = rows.map(row => row.id);
      if (sameIds(normalizedSelection(existing), incoming) || !confirmEquipmentReplacement(existing, incoming)) return;
      if (readDraft(key).raw !== lastWritten.current) {
        throw new Error('The equipment draft changed in another window. Reopen Chapter 7 before importing.');
      }
      edit(incoming.map(newRow));
      setNotice(unified?'Equipment IDs imported. Check the list before saving the report.':'Equipment IDs imported. Update equipment info to apply them.');
    } catch (reason) {
      if (active.current && currentTarget.current === target) setError(errorText(reason, 'Unable to import EquipmentID.docx.'));
    } finally {
      request.current = false;
      release();
      if (active.current) setBusy(undefined);
    }
  }

  async function update() {
    if (!canUpdate || request.current || !sha256) return;
    const release = beginOperation();
    if (!release) return;
    request.current = true;
    setBusy('update');
    setError('');
    setNotice('');
    try {
      const result = await updateWorkingCopyEquipment(projectId, {
        expected_revision: state.revision, expected_sha256: sha256,
      }, {
        reportIds: ids.filter((id): id is string => !!id),
        ...(availableSeed?.catalog_sha256 ? { catalogSha256: availableSeed.catalog_sha256 } : {}),
        ...(canReplace && replaceReviewed ? { replaceReviewed: true } : {}),
      });
      if (!active.current || currentTarget.current !== target) return;
      if (!('outputs' in result)) throw new Error('Add equipment IDs, then try the update again.');
      discard();
      setNotice('Equipment information updated.');
      onChanged(result);
    } catch (reason) {
      if (active.current && currentTarget.current === target) setError(errorText(reason, 'Unable to update equipment information.'));
    } finally {
      request.current = false;
      release();
      if (active.current) setBusy(undefined);
    }
  }

  return <section className="report-equipment-editor" aria-label="Equipment list" aria-busy={!!busy}>
    <ActionBar label="Equipment actions" className="report-equipment-toolbar">
      <ActionButton icon="new-project" type="button" disabled={locked || stale} onClick={add}>
        Add equipment
      </ActionButton>
      <ActionButton icon="file" type="button" disabled={locked || stale} onClick={() => picker.current?.click()}>
        Import EquipmentID.docx…
      </ActionButton>
      <ActionButton icon="diagnostics" variant="quiet" disabled={locked || stale} onClick={checkEquipment}>
        Check equipment
      </ActionButton>
      {unified && !original.length && !!availableSeed?.ids.length && !dirty &&
        <ActionButton size="compact" disabled={!canUpdate} onClick={()=>edit(rows,true)}>Use listed IDs</ActionButton>}
      <input type="file" ref={picker} accept=".docx" hidden aria-label="EquipmentID document"
        onChange={event => {
          const file = event.currentTarget.files?.[0];
          event.currentTarget.value = '';
          if (file) void importIds(file);
        }}/>
      {!unified && <ActionButton icon="refresh" variant="primary" className="report-equipment-update" type="button"
        disabled={!canUpdate}
        onClick={() => void update()}>
        {busy === 'update' ? 'Updating equipment info…' : 'Update equipment info'}
      </ActionButton>}
    </ActionBar>
    {error && <p role="alert">{error}</p>}
    {!chapter && <p role="status">Loading equipment list…</p>}
    {chapter && !table && <p role="alert">The current Word report has no compatible Chapter 7 equipment table.</p>}
    {reviewing && !availableSeed && <p role="status">Checking project equipment and calibration…</p>}
    {availableSeed?.catalog_error && <p role="alert">{availableSeed.catalog_error}</p>}
    {availableSeed?.conflicts?.map(issue => <p key={issue} role="alert">{issue}</p>)}
    {availableSeed?.error && <p role="alert">{availableSeed.error}{' '}
      <button className="report-editor-link" type="button" disabled={disabled || !!busy}
        onClick={checkEquipment}>Retry</button></p>}
    {stale && <p role="alert">The report changed. Review these draft IDs before applying them to this report.{' '}
      <button className="report-editor-link" type="button" disabled={locked} onClick={() => edit(rows)}>Use earlier IDs</button>
    </p>}
    {!stale && availableSeed?.candidates && <div className="report-equipment-review">
      {availableSeed.period && <span>Dates tested · {availableSeed.period}</span>}
      {!!availableSeed.ids.length && !original.length && <span>Verify the listed IDs against the equipment used.</span>}
      {!!suggested.length && <div>
        <ActionButton icon="plus" size="compact" disabled={locked} onClick={() => append(suggested.map(item => item.id))}>
          Add suggested ({suggested.length})
        </ActionButton>
        <span>{suggested.map(item => item.fields[0] + ' · ' + item.id).join(' / ')}</span>
      </div>}
      {!!choices.length && <details open={choices.length <= 3}>
        <summary>Choose equipment actually used ({choices.length})</summary>
        {choices.map(item => <div key={item.id}>
          <ActionButton icon="plus" size="compact" disabled={locked} onClick={() => append([item.id])}>{item.id}</ActionButton>
          <span>{item.fields[0]} · {item.fields[1]} {item.notice}</span>
        </div>)}
      </details>}
      {availableSeed.categories?.filter(type => !included.has(type) && !candidates.some(item => item.category === type))
        .map(type => <span key={type}>{type} · No matching entry. Check the equipment ID.</span>)}
      {!!changes.length && <div className="report-equipment-differences">
        <strong>Word values retained</strong>
        {changes.map(item => <span key={item.id}>{item.id} · Catalog · {item.fields.filter((_, i) => i !== 2).join(' / ')} {item.notice}</span>)}
        {canReplace && <label><input type="checkbox" disabled={locked} checked={replaceReviewed}
          onChange={event => unified?edit(rows,false,event.currentTarget.checked):setReplaceReviewed(event.currentTarget.checked)} />
          Use verified catalog changes for {changes.filter(item => item.can_replace).map(item => item.id).join(', ')}
        </label>}
      </div>}
    </div>}
    {table && <div className="report-equipment-scroll" role="region" aria-label="Equipment table" tabIndex={0}>
      <table className="report-equipment-table">
        <thead><tr>{columns.map(heading => <th scope="col" key={heading}>{heading}</th>)}
          <th scope="col" aria-label="Actions" /></tr></thead>
        <tbody>{rows.map((row, index) => {
          const id = asId(row.id);
          const source = byKey.get(row.key);
          const preview = registry.get(id);
          const wordValue = source && asId(source.id) === id ? source.cells : byId.get(id);
          const value = wordValue ?? preview?.fields;
          const idIssue = errors[index] || (value && unmatched.has(id) ? 'Equipment ID not found in the calibration workbook.' : '');
          const input = <input aria-label={'Equipment ID, row ' + (index + 1)} aria-invalid={!!idIssue}
            className="report-equipment-id" autoComplete="off" spellCheck={false} value={row.id} disabled={locked || stale}
            ref={element => {
              if (element) inputRefs.current.set(row.key, element);
              else inputRefs.current.delete(row.key);
            }}
            onChange={event => edit(rows.map(item => item.key === row.key ? { ...item, id: event.target.value } : item))}
            onKeyDown={event => {
              if (event.key !== 'Enter') return;
              event.preventDefault();
              const next = rows[index + 1];
              if (next) inputRefs.current.get(next.key)?.focus();
              else if (row.id.trim()) add();
            }}
            onPaste={event => {
              const values = event.clipboardData.getData('text').split(/[\s,;，；]+/).filter(Boolean);
              if (values.length < 2) return;
              event.preventDefault();
              append(values, !row.id.trim() && !existingKeys.has(row.key) ? row.key : undefined);
            }}/>;
          return <tr key={row.key}>
            {fieldNames.map((field, column) => {
              const content = field === null ? input : value?.[column]?.trim() || '—';
              const dateField = field === 'last_calibration' || field === 'calibration_due';
              const partialDate = dateField && /^(?:\d{4}[-/.年]\d{1,2}月?|\d{1,2}[-/.]\d{4})$/.test(value?.[column]?.trim() ?? '');
              const warning = field === null ? idIssue : value && (
                (field === 'calibration_due' && (wordValue ? statistics?.calibration_notes?.[id] : preview?.notice)) ||
                (wordValue && statistics?.cell_issues?.[id]?.[field]) ||
                (field === 'calibration_due' && expired.has(id) ? 'Calibration expired. Due date: ' + content : '') ||
                (partialDate ? 'The day is missing. Confirm the calibration date.' : '') ||
                (!value[column]?.trim() && incomplete.has(id) ? columns[column] + ' is missing from the calibration workbook.' : '')
              );
              return <td key={columns[column]}>
                <CellIssue message={warning || ''}>{content}</CellIssue>
              </td>;
            })}
            <td className="report-equipment-row-actions">
              <IconButton icon="trash" variant="risk" label={'Remove equipment, row ' + (index + 1)}
                disabled={locked || stale} onClick={() => edit(rows.filter(item => item.key !== row.key))} />
            </td>
          </tr>;
        })}
        {!rows.length && <tr><td colSpan={6}>No equipment IDs listed.</td></tr>}</tbody>
      </table>
    </div>}
    {dirty && <div className="report-equipment-feedback">
      {retained ? <small>Equipment draft retained on this computer.</small> : <small role="alert">Unable to retain the equipment draft on this computer.</small>}
      <button className="report-editor-link" type="button" onClick={discard} disabled={disabled || !!busy}>Discard changes</button>
    </div>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
