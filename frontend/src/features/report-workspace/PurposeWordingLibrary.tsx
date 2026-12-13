import { ActionButton, SearchField } from "../../components/common/Actions";
import { useEffect, useState } from 'react';
import { createPurposeTemplate, getPurposeTemplates, inspectPurposeTemplate, type PurposeSource, type PurposeTemplate } from '../../api/reportPurpose';

type Props = {
  text: string;
  templateId: string | null;
  disabled: boolean;
  onUse: (template: PurposeTemplate) => void;
};

export function PurposeWordingLibrary({ text, templateId, disabled, onUse }: Props) {
  const [templates, setTemplates] = useState<PurposeTemplate[]>([]);
  const [load, setLoad] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [selectedId, setSelectedId] = useState(templateId || '');
  const [filter, setFilter] = useState('');
  const [source, setSource] = useState<PurposeSource | null>(null);
  const [candidates, setCandidates] = useState<PurposeSource[]>([]);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  useEffect(() => {
    let current = true;
    setLoaded(false);
    setLoadError('');
    getPurposeTemplates().then(({ templates }) => {
      if (current) { setTemplates(templates); setLoaded(true); }
    }).catch(cause => {
      if (current) setLoadError(cause instanceof Error ? cause.message : 'Could not load saved wording.');
    });
    return () => { current = false; };
  }, [load]);

  const selected = templates.find(item => item.id === selectedId);
  const query = filter.trim().toLowerCase();
  const matches = templates.filter(item => [item.name, item.source_name, item.text].some(value => value.toLowerCase().includes(query)));

  function chooseSource(item: PurposeSource | null) {
    setSource(item);
    setName(item?.source_name.replace(/\.docx$/i, '').slice(0, 160) || '');
  }
  async function inspect(files: File[]) {
    setBusy(true);
    setError('');
    setNotice('');
    const extracts: PurposeSource[] = [];
    const failures: string[] = [];
    const normalize = (value: string) => value.trim().replace(/\s+/g, ' ');
    const seen = new Set(templates.map(t => normalize(t.text)));
    let duplicates = 0;
    try {
      for (const file of files) {
        try {
          const item = await inspectPurposeTemplate(file);
          const key = normalize(item.text);
          if (seen.has(key)) { duplicates++; continue; }
          extracts.push(item);
          seen.add(key);
        } catch (cause) {
          failures.push(file.name + ' · ' + (cause instanceof Error ? cause.message : 'Could not extract Purpose.'));
        }
      }
      setCandidates(extracts);
      chooseSource(extracts[0] || null);
      if (duplicates) setNotice(`${duplicates} duplicate wording ${duplicates === 1 ? 'entry' : 'entries'} skipped.`);
      setError(failures.join('\n'));
    } finally { setBusy(false); }
  }
  async function saveTemplate() {
    if (!source) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const item = await createPurposeTemplate({ ...source, name: name.trim() });
      setTemplates(list => [item, ...list.filter(existing => existing.id !== item.id)]);
      setSelectedId(item.id);
      setFilter('');
      const remaining = candidates.filter(candidate => candidate.source_sha256 !== source.source_sha256);
      setCandidates(remaining);
      chooseSource(remaining[0] || null);
      setNotice('Wording saved for use across projects.');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save wording.');
    } finally { setBusy(false); }
  }
  return <div className="purpose-library">
    {loadError && <div role="alert">{loadError} <ActionButton icon="refresh" size="compact" type="button" onClick={() => setLoad(i => i + 1)}>Retry loading wording</ActionButton></div>}
    {!loaded && !loadError && <p role="status">Loading saved wording…</p>}
    {loaded && templates.length === 0 && <p>No saved Purpose wording yet.</p>}
    {templates.length > 0 && <>
      <div>Find wording<SearchField label="Find wording" value={filter} onChange={event => { setFilter(event.target.value); setSelectedId(''); }} placeholder="Name, report or text" /></div>
      <label>Saved Purpose wording<select value={selectedId} onChange={event => setSelectedId(event.target.value)}>
        <option value="">{matches.length ? 'Select wording to preview' : 'No matching wording'}</option>
        {matches.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      {selected && <div className="purpose-wording-preview">
        {selected.source_name && <small>Source report · {selected.source_name}</small>}
        <blockquote>{selected.text}</blockquote>
        <ActionButton icon="copy" size="compact" type="button" disabled={disabled || busy} onClick={() => onUse(selected)}>
          {text ? 'Replace text with this wording' : 'Use this wording'}
        </ActionButton>
      </div>}
    </>}
    <details><summary>Add reusable wording</summary>
      <fieldset disabled={busy || disabled || !loaded} className="purpose-library">
        <label>Extract Purpose from a Word report<input type="file" accept=".docx" multiple onChange={event => {
          const files = Array.from(event.target.files || []);
          event.target.value = '';
          if (files.length) void inspect(files);
        }} /></label>
        {candidates.length > 1 && <label>Candidate source<select value={source?.source_sha256 || ''} onChange={event =>
          chooseSource(candidates.find(item => item.source_sha256 === event.target.value) || null)
        }>{candidates.map(item => <option key={item.source_sha256} value={item.source_sha256}>{item.source_name}</option>)}</select></label>}
        {text.trim() && !source && <button type="button" onClick={() => {
          const previous = templates.find(item => item.id === templateId);
          setSource({ text, source_name: previous?.source_name || '', source_sha256: previous?.source_sha256 || '' });
          setName(''); setError(''); setNotice('');
        }}>Use this project’s wording</button>}
        {source && <>
          {source.source_name && <small>Extracted from {source.source_name}</small>}
          <label>Wording name<input maxLength={160} value={name} onChange={e => setName(e.target.value)} /></label>
          <label>Reusable text<textarea rows={5} maxLength={40000} value={source.text}
            onChange={e => setSource({ ...source, text: e.target.value })} /></label>
          <small>Replace values specific to the source project with field names or editable wording.</small>
          <ActionButton icon="save" size="compact" type="button" disabled={!name.trim() || !source.text.trim()} onClick={() => void saveTemplate()}>Save reusable wording</ActionButton>
        </>}
      </fieldset>
    </details>
    {busy && <small role="status">Processing wording…</small>}
    {notice && <small role="status">{notice}</small>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
