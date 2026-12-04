import type { ReactNode } from 'react';
import type { ReportChange } from '../../api/reportAuthoring';
import { preparationFields } from './useReportPreparation';

const chapters = ['Header','Purpose','Conclusions','Sample description','Test description','Test methods and requirements','Results','Equipment'];
function chapterOf(change:ReportChange) {
  if (typeof change.chapter === 'number') return change.chapter;
  if (change.id === 'purpose' || change.id === 'reuse.purpose') return 1;
  if (change.id === 'reuse.intro' || change.id === 'reuse.summary') return 2;
  if (change.id.startsWith('reuse.method.')) return 5;
  const extra = change.id.match(/^reuse\.extra\.(\d+)\./);
  if (extra) return Number(extra[1]);
  if (change.id.startsWith('header.') || change.label.startsWith('Header')) return 0;
  if (change.id.startsWith('matrix:')) return change.id === 'matrix:4' ? 4 : change.id === 'matrix:5' ? 5 : 6;
  const number = change.label.match(/^(\d+)\./);
  return number ? Number(number[1]) : -1;
}

function grouped<T>(items:ReportChange[], key:(change:ReportChange) => T) {
  const groups = new Map<T,ReportChange[]>();
  for (const change of items) {
    const id = key(change);
    if (!groups.has(id)) groups.set(id,[]);
    groups.get(id)!.push(change);
  }
  return [...groups];
}

export function ReportPreviewSections({changes,render,selected,choose,disabled,importing}: {
  changes:ReportChange[]; render:(change:ReportChange) => ReactNode; selected:Set<string>;
  choose:(ids:string[],checked:boolean) => void; disabled:boolean; importing?:boolean;
}) {
  function select(label:string,items:ReportChange[]) {
    const ids = items.flatMap(preparationFields).map(field => field.id);
    const count = ids.filter(id => selected.has(id)).length;
    return <label><input type="checkbox" disabled={disabled} checked={count === ids.length}
      ref={node => { if (node) node.indeterminate = count > 0 && count < ids.length; }}
      onChange={event => choose(ids,event.target.checked)} />{label} · {count}/{ids.length}</label>;
  }
  return <>{grouped(changes,chapterOf).sort(([a],[b]) => a-b).map(([number,items]) =>
    <details open key={number} className="report-preview-chapter">
      <summary>{number < 0 ? 'Project information' : number + '. ' + (chapters[number] ?? 'Report content')}</summary>
      {number === 1 && items.some(item => item.id === 'reuse.purpose') &&
        <p>Choose one Purpose. Selecting historical wording replaces the project wording in this copy only.</p>}
      {number === 5 && items.some(item => item.id.startsWith('reuse.method.')) &&
        <p>Review each historical method before reuse. Conditions and requirements come from the current Matrix.</p>}
      {grouped(items,item => item.id.startsWith('reuse.')).map(([historical,source]) => <section key={String(historical)}>
        {select(importing ? 'Select fields' : historical ? 'Reuse historical content' : 'Use project values',source)}
        {grouped(source,item => item.id.match(/^sample\.(\d+)\./)?.[1] ?? '').map(([sample,rows]) =>
          <div key={sample}>{sample && <h4>Sample {sample}</h4>}{rows.map(render)}</div>)}
      </section>)}
    </details>)}</>;
}
