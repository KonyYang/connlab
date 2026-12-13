import { useEffect, useState } from 'react';
import { getChapterPatterns, inspectChapterPatterns, saveChapterPattern, type ChapterPattern } from '../../api/reportChapters';

type Props = {
  projectId: string; number: number; disabled: boolean; current: ChapterPattern;
  initiallyOpen?: boolean; testItems: string[]; onUse: (pattern: ChapterPattern) => void; tableOnly?:boolean;
};

export function ChapterPatterns({ projectId, number, current, disabled, testItems, onUse, initiallyOpen, tableOnly }: Props) {
  const [items, setItems] = useState<ChapterPattern[]>([]);
  const [candidates, setCandidates] = useState<ChapterPattern[]>([]);
  const [candidate, setCandidate] = useState<ChapterPattern | null>(null);
  const [search, setSearch] = useState('');
  const [id, setId] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  useEffect(() => {
    let active = true;
    getChapterPatterns(projectId, number).then(list => { if (active) setItems(list.filter(item => item.kind !== 'method_table')); })
      .catch(reason => { if (active) setError(String(reason)); });
    return () => { active = false; };
  }, [projectId, number]);

  const selected = items.find(item => item.id === id);
  const words = new Set(testItems.join(' ').toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(w => w.length > 2));
  const score = (item: ChapterPattern) => (item.conditions+' '+item.name).toLowerCase()
    .split(/[^\p{L}\p{N}]+/u).filter(w => words.has(w)).length;
  const filtered = items.filter(item=>!tableOnly || item.rows).filter(item => [item.name, item.conditions, item.source_name, item.text]
    .some(value => value.toLowerCase().includes(search.toLowerCase()))).sort((a,b) => score(b) - score(a));
  async function inspect(files: File[]) {
    setBusy(true); setError(''); setCandidate(null);
    try {
      const list = (await inspectChapterPatterns(projectId, number, files)).filter(item => item.kind !== 'method_table');
      setCandidates(list); setNotice(list.length ? '' : 'No supported chapter paragraphs found in these reports.');
    } catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  }
  async function save() {
    if (!candidate) return;
    setBusy(true); setError('');
    try {
      const result = await saveChapterPattern(projectId, candidate);
      setItems(old => [result, ...old.filter(item => item.id !== result.id)]);
      setId(result.id || ''); setCandidate(null); setNotice('Saved to reusable chapter wording.');
    } catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  }
  return <details open={initiallyOpen}><summary>{tableOnly ? 'Summary table layouts' : 'Reusable wording and summary tables'}</summary>
    <fieldset disabled={disabled || busy}>
      <label>Find by wording, report or applicable test<input type="search" value={search} onChange={e => setSearch(e.target.value)} /></label>
      <label>Saved templates<select value={id} onChange={e => setId(e.target.value)}>
        <option value="">Select a template</option>
        {filtered.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      {selected && <section><blockquote>{selected.text}</blockquote>
        <small>{selected.source_name} · {selected.source_title} · {selected.conditions}</small>
        {selected.rows && <p>Summary table · {selected.rows.length} rows</p>}
        <button type="button" onClick={() => onUse(selected)}>{tableOnly ? 'Add table layout only' : 'Use in selected paragraph'}</button>
      </section>}
      <details><summary>Add a template</summary>
        <label>Historical Word reports<input type="file" accept=".docx" multiple onChange={e => {
          const files = Array.from(e.target.files || []); e.target.value = ''; if (files.length) void inspect(files);
        }} /></label>
        {!!candidates.length && <label>Extracted candidates<select value="" onChange={e => {
          if (e.target.value) setCandidate(candidates[Number(e.target.value)]);
        }}><option value="">Select wording to curate</option>
          {candidates.map((c,i) => <option key={i} value={i}>{c.source_name} · {c.name}{c.rows ? ' · Table' : ''}</option>)}
        </select></label>}
        <button type="button" onClick={() => setCandidate(current)}>Start from selected project paragraph</button>
        {candidate && <section>
          <label>Template name<input value={candidate.name} onChange={e => setCandidate({...candidate, name:e.target.value})} /></label>
          <label>Applicable tests or conditions<input value={candidate.conditions} onChange={e => setCandidate({...candidate, conditions:e.target.value})} /></label>
          <label>Reusable wording<textarea rows={4} value={candidate.text} onChange={e => setCandidate({...candidate, text:e.target.value})} /></label>
          <p>Replace project-specific wording and conclusions with fields such as {'{{product}}'}.</p>
          {candidate.rows && <p>{candidate.rows.length} table rows · measurements will be filled for each project.</p>}
          <button type="button" disabled={!candidate.name.trim() || !candidate.text.trim()} onClick={() => void save()}>Save reusable template</button>
        </section>}
      </details>
    </fieldset>
    {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
  </details>;
}
