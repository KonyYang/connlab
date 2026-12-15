import { ActionButton } from "../../components/common/Actions";
import { useEffect, useState } from 'react';
import {
  getChapterPatterns, inspectChapterPatterns, type ChapterBlock, type ChapterEdit, type ChapterPattern, type MethodSource,
} from '../../api/reportChapters';
import { displayText } from './wordingBody';
import './methodTable.css';

type Table = Extract<ChapterBlock,{kind:'table'}>;
const headings = ['Item','Test Method','Condition','Requirement'];
const normalize = (value:string) => value.trim().replace(/\s+/g,' ').toLowerCase();

export function isMethodTable(table:Pick<Table,'rows'|'layout'>) {
  return table.rows.length > 1 && /^(?:(?:test )?items?|test group id:)$/.test(normalize(table.rows[0][0] ?? ''))
    && headings.slice(1).every((name,i) => normalize(table.rows[0][i+1] ?? '') === normalize(name))
    && table.rows.every(row => row.length === headings.length)
    && !table.layout.some(row => row.some(cell => cell.span !== 1 || cell.merge));
}

type Origin = Omit<MethodSource,'columns'>;
export type MethodCell = {origin:Origin;column:number;value:string};
export function methodSources(cells:MethodCell[],edits:Record<string,ChapterEdit>):MethodSource[] {
  const groups = new Map<Origin,number[]>();
  for (const {origin,column,value} of cells) {
    if (edits[origin.block_id]?.rows?.[origin.row]?.[column] !== value) continue;
    groups.set(origin,[...(groups.get(origin) ?? []),column]);
  }
  return [...groups].map(([origin,columns]) => ({...origin,columns}));
}

type Candidate = {pattern:ChapterPattern; row:number; values:string[]};
function tests(patterns:ChapterPattern[]) {
  return patterns.flatMap(pattern => {
    if (!pattern.source_sha256 || !pattern.rows || !isMethodTable({rows:pattern.rows,layout:pattern.layout ?? []})) return [];
    return pattern.rows.slice(1).map((values,i) => ({pattern,row:i+1,values}))
      .filter(item => item.values.some(value => value.trim()) && !item.values.some(value => /\{\{.*?\}\}/.test(value)));
  });
}

function MethodSelection({items,current,editable,use}: {
  items:Candidate[];current:string[];editable:boolean[];use:(source:Candidate,columns:number[]) => void;
}) {
  const [index,setIndex] = useState('');
  const [selected,setSelected] = useState<number[]>([]);
  const candidate = index ? items[Number(index)] : undefined;
  const marked=(value:string)=>/[*#^][ \t]*$/m.test(value);
  const available = candidate ? [1,2,3].filter(c => editable[c] && !!candidate.values[c].trim() &&
    !marked(current[c]) && !marked(candidate.values[c]) && current[c] !== candidate.values[c]) : [];
  const columns = available.filter(c => selected.includes(c));
  return <>
    <label>Source test<select value={index} onChange={event => {setIndex(event.target.value);setSelected([]);}}>
      <option value="">Choose a test…</option>
      {items.map(({pattern,row,values},i) => <option key={i} value={i}>
        {values[0]} · {pattern.source_name} · Row {row+1}
      </option>)}
    </select></label>
    {candidate && <>
      <p>{candidate.pattern.source_title} · {candidate.pattern.source_name} · Row {candidate.row+1}</p>
      {[1,2,3].map(c => <div key={c} className="method-difference">
        <label><input type="checkbox" aria-label={'Use ' + headings[c]} disabled={!available.includes(c)}
          checked={columns.includes(c)} onChange={event => setSelected(event.target.checked ? [...selected,c] : selected.filter(x => x !== c))} />{headings[c]}</label>
        <div><small>Current</small>{displayText(current[c]) || '—'}</div>
        <div><small>Source</small>{displayText(candidate.values[c]) || '—'}
          {(marked(current[c]) || marked(candidate.values[c])) && <small>Check the linked note in Word.</small>}
        </div>
      </div>)}
      {!available.length && <p>No different values can be copied into editable fields.</p>}
      <ActionButton icon="copy" size="compact" type="button" disabled={!columns.length}
        onClick={() => use(candidate,columns)}>Use selected fields</ActionButton>
    </>}
  </>;
}

export function MethodTable({projectId,block,rows,cells,change}: {
  projectId:string;block:Table;rows:string[][];cells:MethodCell[];
  change:(rows:string[][],cells:MethodCell[]) => void;
}) {
  const [row,setRow] = useState<number>();
  const [history,setHistory]=useState<ChapterPattern[]>([]);
  function update(r:number,columns:number[],values:string[],origin?:Origin) {
    const next = rows.map((line,i) => i === r ? line.map((value,c) => columns.includes(c) ? values[c] : value) : line);
    const remaining = cells.filter(cell => cell.origin.block_id !== block.id || cell.origin.row !== r || !columns.includes(cell.column));
    if (origin) for (const column of columns) {
      if (values[column] !== block.rows[r][column]) remaining.push({origin,column,value:values[column]});
    }
    change(next,remaining);
  }
  function field(r:number,c:number) {
    const label = r ? rows[0][c].trim() || headings[c] : 'Column ' + (c+1);
    const test = rows[r][0] || 'Row ' + (r+1);
    const source = cells.find(cell => cell.origin.block_id === block.id && cell.origin.row === r && cell.column === c)?.origin;
    return <div key={c}>
      {block.editable_cells[r]?.[c] ? <label>{label}<textarea rows={1} aria-label={r ? test + ' · ' + label : label}
        value={rows[r][c]} onChange={event => update(r,[c],rows[r].map((v,j) => j === c ? event.target.value : v))} /></label>
        : <div><strong>{label}</strong><p>{rows[r][c] || '—'}</p></div>}
      {source && <small>From {source.source_name} · Row {source.source_row+1}</small>}
      {rows[r][c] !== block.rows[r][c] && <details><summary>Original</summary><p>{block.rows[r][c] || '—'}</p></details>}
    </div>;
  }
  return <div className="method-table">
    {rows.slice(1).map((values,i) => {
      const r = i+1;
      const test = values[0] || 'Row ' + (r+1);
      return <section key={r} aria-label={test}>
        <div className="method-fields">{values.map((_,c) => field(r,c))}</div>
        {block.editable_cells[r]?.slice(1).some(Boolean) && <ActionButton icon="library" size="compact" variant="quiet" type="button"
          aria-expanded={row === r} onClick={() => setRow(row === r ? undefined : r)}>
          {row === r ? 'Close source selection' : 'Reuse method for ' + test}
        </ActionButton>}
        {row === r && <MethodSourcePicker projectId={projectId} current={values} history={history} remember={setHistory}
          editable={block.editable_cells[r]} use={({pattern,row:source_row,values:source},columns) => {
            update(r,columns,source,{block_id:block.id,row:r,source_row,source_name:pattern.source_name,
              source_sha256:pattern.source_sha256,source_title:pattern.source_title});
            setRow(undefined);
          }} />}
      </section>;
    })}
    {block.editable_cells[0]?.some(Boolean) && <details><summary>Column headings</summary>
      <div className="method-fields">{rows[0].map((_,c) => field(0,c))}</div>
    </details>}
  </div>;
}

export function MethodSourcePicker({projectId,current,editable,use,history,remember}: {
  history:ChapterPattern[]; remember:(items:ChapterPattern[])=>void;
  projectId:string; current:string[]; editable:boolean[];
  use:(source:Candidate,columns:number[])=>void;
}) {
  const [saved,setSaved] = useState<ChapterPattern[]>([]);
  const [uploaded,setUploaded] = useState(history);
  const [reading,setReading] = useState(false);
  const [error,setError] = useState('');
  const [libraryError,setLibraryError] = useState('');
  useEffect(() => {
    let current = true;
    getChapterPatterns(projectId,5).then(
      items => { if (current) {setSaved(items);setLibraryError('');} },
      () => { if (current) setLibraryError('Saved templates are unavailable. Reopen to retry or choose a Word file.'); },
    );
    return () => {current = false;};
  },[projectId]);
  async function inspect(files:File[]) {
    if (!files.length) return;
    setReading(true);setError('');setUploaded([]);
    try {
      const list = await inspectChapterPatterns(projectId,5,files);
      setUploaded(list);
      if (!tests(list).length) setError('No reusable four-column test rows found. Choose a Word report with a standard Chapter 5 table.');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to read the selected reports. Try another Word file.');
    } finally {setReading(false);}
  }
  return <div className="method-source">
    <label>Word templates or reports<input type="file" accept=".docx" multiple disabled={reading} onChange={event => {
      void inspect(Array.from(event.target.files ?? []));event.target.value = '';
    }} /></label>
    {libraryError && <p role="alert">{libraryError}</p>}
    {error && <p role="alert">{error}</p>}
    {reading ? <p role="status">Reading test methods…</p> :
      <MethodSelection key={saved.length + '-' + uploaded.length} items={tests([...uploaded,...saved])}
        current={current} editable={editable} use={(source,columns)=>{remember(uploaded);use(source,columns);}} />}
  </div>;
}
