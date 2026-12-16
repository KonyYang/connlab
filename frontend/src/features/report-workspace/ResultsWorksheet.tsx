import {useCallback, useLayoutEffect, useMemo, useRef, useState} from 'react';
import type {Project} from '../../api/client';
import type {Outcome, WorksheetGroup, WorksheetRow as Step, WordGroup} from '../../api/resultsWorksheet';
import {ActionBar, ActionButton} from '../../components/common/Actions';
import {UiIcon} from '../../components/common/UiIcon';
import type {StepLink} from './stepLink';
import {compareGroup, locateTarget} from './worksheetComparison';
import {initialStep, rememberStep, useWorksheet} from './useWorksheet';
import {rowKey, type Entry} from './worksheetEdits';
import {identify, WorksheetRow, WorksheetTools} from './WorksheetCells';
import {BatchNotice, WorksheetBatch} from './WorksheetBatch';
import {MeasurementImport} from './MeasurementImport';
import './resultsWorksheet.css';

type Navigation = {
  project: Project; back: () => void; openReport: (step: StepLink | null) => void;
};
type Shared = {
  target: StepLink | null; onPendingChange?: (pending:boolean)=>void;
};
type Embedded = Shared & {
  projectId:string; reportRevision?:number|string; disabled?:boolean; onStepChange?:(step:StepLink)=>void;
};
export default function ResultsWorksheet({target,onPendingChange,...navigation}: Shared & Navigation) {
  return <Frame projectId={navigation.project.project_id} target={target} navigation={navigation}
    onPendingChange={onPendingChange}/>;
}
export function EmbeddedResultsWorksheet(props:Embedded) {
  return <Frame {...props}/>;
}
type Props=Embedded & {navigation?:Navigation};
function Frame(props:Props) {
  const [attempt,retry]=useState(0);
  return <Sheet key={JSON.stringify([props.projectId,props.target,props.reportRevision,attempt])}
    {...props} retry={()=>retry(n=>n+1)}/>;
}
const decisionStatus: Record<Outcome,string> = {
  pass:'Result confirmed',fail:'Result confirmed',pending:'Pending review',not_applicable:'Not applicable',
};
function statusOf(entries:Map<string,Entry>,outcome?:Outcome) {
  const issues=Array.from(entries.values()).filter(e=>e.status);
  const problem=issues.find(e=>e.status==='conflict' || e.status==='failed' || e.status==='rejected');
  const label=problem?.status==='conflict'?'Conflict':problem?.status==='rejected'?'Check observation':
    problem?'Save failed':issues.some(e=>e.status==='confirming')?'Confirming…':issues.length?'Saving…':
    outcome?decisionStatus[outcome]:Array.from(entries.values()).some(e=>e.saved)?'Draft saved':'';
  return {problem,label,pending:issues.length>0};
}
function Sheet({projectId,target,navigation,retry,onStepChange,onPendingChange,disabled}: Props & {retry:()=>void}) {
  const [origin]=useState(target);
  const {plan,word,error,edits,entries}=useWorksheet(projectId,origin);
  const [chosen,choose]=useState<StepLink>();
  const initial=useMemo(()=>plan && initialStep(plan,origin),[plan,origin]);
  const selected=chosen ?? initial;
  const location=useMemo(()=>plan && locateTarget(plan,selected ?? null),[plan,selected]);
  const group=location?.group;
  const comparison=useMemo(()=>plan && group && compareGroup(plan,group,word),[plan,group,word]);
  const active=comparison?.rows.find(row=>row.step===location?.row);
  const activeKey=group && active && rowKey(identify(group.id,active));
  const current=activeKey?entries.get(activeKey):undefined;
  const confirmed=!!current?.saved?.decision && !!word?.basis && current.value.basis===word.basis &&
    !!active && !active.unmatched && !active.differences.includes(2) &&
    current.value.base_result===active.values[4] && current.value.base_comment===active.values[5];
  const {pending:unsaved,problem,label}=statusOf(entries,confirmed ? current.saved?.decision?.outcome : undefined);
  const [importMode,openImport]=useState<'step'|'all'>();
  const importing=!!importMode;
  const blocked=useMemo(()=>new Set(edits?.data.blocked?.map(rowKey)),[edits]);
  const measurements=useMemo(()=>{
    const data=edits?.data;
    if (!data?.measurements?.length || !group || !comparison) return;
    const versions=new Map(data.rows.map(row=>[rowKey(row),row.version]));
    const matches=new Map(comparison.rows.map(match=>[rowKey(identify(group.id,match)),match]));
    return new Map(data.measurements.map(row=>{
      const key=rowKey(row);
      return [key,{row,version:versions.get(key) ?? 0,match:matches.get(key)}];
    }));
  },[edits,group,comparison]);
  function measurementCurrent(key:string,expected?:number) {
    const measurement=measurements?.get(key);
    if (!measurement || measurement.row.status!=='confirmed' || blocked.has(key)) return false;
    const {row,version,match}=measurement;
    const entry=entries.get(key);
    return match && !!word?.basis && row.basis===word.basis && !match.unmatched &&
      !match.differences.includes(2) && !match.step.execution_issue &&
      (expected===undefined || expected===version) && (entry?.saved?.version ?? 0)===version &&
      !entry?.needsRefresh && !entry?.status && (!entry || entry.value.basis===word.basis &&
        entry.value.base_result===match.values[4] && entry.value.base_comment===match.values[5]);
  }
  function measurementFor(key:string) {
    const row=measurements?.get(key)?.row;
    if (!row || row.status!=='confirmed') return row;
    // The signed ΔR depends on one exact initial revision, including no draft (v0).
    const initial=row.baseline;
    return measurementCurrent(key) && (!initial || measurementCurrent(rowKey(initial),initial.draft_version))?
      row:{...row,status:'review' as const};
  }
  const writeLocked=importing || !!(edits?.batchBusy || edits?.batchRetryable || edits?.snapshotBusy);
  const pending=unsaved || writeLocked;
  const [batch,setBatch]=useState<'fill'|'review'>();
  const [receipt,showReceipt]=useState('');
  useLayoutEffect(()=>{ if (unsaved) showReceipt(''); },[unsaved]);
  const closeBatch=useCallback((message='')=>{setBatch(undefined);showReceipt(message);},[]);
  const normal=useMemo(()=>plan?.groups.some(g=>g.rows.some(r=>r.normal_result)),[plan]);
  const suggestions=Array.from(entries.values()).some(e=>e.saved?.suggestion_id && !e.saved.decision && !e.status && !e.needsRefresh);
  const tab=useRef<HTMLButtonElement>(null);
  const table=useRef<HTMLDivElement>(null);
  const state=error?'unavailable':word?.status ?? 'loading';
  const callbacks=useRef({onPendingChange,onStepChange});
  callbacks.current={onPendingChange,onStepChange};
  useLayoutEffect(()=>{callbacks.current.onPendingChange?.(pending);},[pending]);
  useLayoutEffect(()=>()=>callbacks.current.onPendingChange?.(false),[]);
  useLayoutEffect(()=>{
    if (!plan || !selected) return;
    rememberStep(plan,origin,selected);
    callbacks.current.onStepChange?.(selected);
  },[plan,selected,origin]);
  const selectStep=useCallback((next:WorksheetGroup,row:Step)=>{
    if (plan) choose({projectId,matrix:plan.matrix_id,group:next.id,row:row.row_id,token:row.token});
  },[plan,projectId]);
  const select=useCallback(({step}:{step:Step})=>{
    if (group && location?.row!==step) selectStep(group,step);
  },[group,location,selectStep]);
  useLayoutEffect(()=>{
    if (!group) return;
    tab.current?.scrollIntoView?.({block:'nearest',inline:'nearest'});
    const cell=table.current?.querySelector<HTMLElement>('tr.is-target td[data-result]');
    if (!chosen) cell?.focus({preventScroll:true});
    cell?.scrollIntoView?.({block:chosen?'nearest':'center',inline:'nearest'});
  },[group]);
  useLayoutEffect(()=>{
    // A late read can enable the requested field but must never reclaim focus.
    const cell=table.current?.querySelector<HTMLElement>('tr.is-target td[data-result]');
    if (word && cell && document.activeElement===cell) {
      cell.querySelector<HTMLTextAreaElement>('textarea:enabled')?.focus({preventScroll:true});
      cell.scrollIntoView?.({block:'nearest',inline:'nearest'});
    }
  },[word]);
  function closeImport(reload:boolean) {
    openImport(undefined);
    if (reload) retry();
    else requestAnimationFrame(()=>table.current?.querySelector<HTMLTextAreaElement>('tr.is-target textarea[data-field=result]')?.focus());
  }
  const project=navigation?.project;
  const readOnly=word && (!word.basis || !edits?.data.editable || disabled);
  return <section className="c6-page" aria-label="Chapter 6 · Test Results">
    {navigation && project && <header className="c6-heading">
      <ActionButton icon="arrow-left" disabled={pending} onClick={navigation.back}>Back to Workbench</ActionButton>
      <div className="c6-identity">{[project.display_project_id || project.project_no, project.product_name].filter(Boolean).join(' · ')}</div>
      <ActionButton icon="reports" disabled={pending} onClick={()=>navigation.openReport(selected ?? null)}>Open full report</ActionButton>
    </header>}
    <div className="c6-sheet" data-worksheet="" data-word-state={state} data-batch-busy={!!edits?.batchBusy}>
      <div className="c6-title">{navigation && <h2>6. Test Results</h2>}
        {plan && <span>Matrix Rev.{plan.revision}</span>}
        {word && <span className="c6-source"><UiIcon name={word.groups.length?'file':'grid'}/>
          {state==='none'?'No project Word report':state==='preparing'?'No published Word report':
            word.groups.length?'Word text · '+word.file_name:'Matrix plan only'}</span>}
        {readOnly ? <span className="c6-readonly"><UiIcon name="lock"/>Read only</span> :
          word && <span className="c6-state">
            <span className="c6-status" role="status" data-error={!!problem}>{edits?.batchBusy?'Saving batch…':label}</span>
            {current?.saved && <span>v{current.saved.version}</span>}
            <span>Word unchanged</span>
          </span>}
      </div>
      {error && <div role="alert" className="c6-warning">{error}
        <ActionButton size="compact" icon="refresh" onClick={retry}>Retry</ActionButton></div>}
      {!plan && !error && <div role="status">Loading test results…</div>}
      {plan && group && comparison && active && activeKey && <>
        {!importing && <ActionBar className="c6-groups" label="Result groups">
          {plan.groups.map(g=><button type="button" key={g.id} ref={g===group?tab:undefined}
            disabled={importing || !g.rows.length} aria-pressed={g===group} onClick={()=>{if(g!==group) selectStep(g,g.rows[0]);}}>{g.label}</button>)}
        </ActionBar>}
        {state==='loading' && <div role="status" className="c6-note">Matrix plan · Checking Word and drafts…</div>}
        {word?.notice && <div className={state==='changed'||state==='unavailable'||state==='unbound'?'c6-warning':'c6-note'}>{word.notice}</div>}
        {edits && <BatchNotice edits={edits} plan={plan} unsaved={unsaved || importing} retry={retry}/>}
        {current?.needsRefresh && !edits?.batchIssue && <div className="c6-warning" role="alert">
          The project changed. Recheck Word and the current Matrix before editing.
          <ActionButton size="compact" icon="refresh" disabled={pending} onClick={retry}>Recheck project</ActionButton>
        </div>}
        {edits?.data.reason && <div className="c6-warning">{edits.data.reason}</div>}
        {problem && edits?.canRecheckInput && <div role="alert" className="c6-warning">
          Review the project again. Unsent text will stay in this tab for you to check.
          <ActionButton size="compact" icon="refresh" onClick={()=>{ if (edits.canRecheckInput) retry(); }}>
            Recheck and keep input
          </ActionButton>
        </div>}
        {problem && problem!==current && <div role="alert" className="c6-warning">
          <ActionButton icon="edit" size="compact" onClick={()=>{
            const local=problem.value;
            choose({projectId,matrix:plan.matrix_id,group:local.group_id,row:local.row_id,token:local.step_token});
          }}>Review unsaved step {problem.value.step_token}</ActionButton>
        </div>}
        {!importing && <div className="c6-label"><h3>{/^group\s/i.test(group.label)?group.label:'Group '+group.label} Test Results</h3>
          <span>{group.rows.length} {group.rows.length===1?'step':'steps'}</span>
          {!batch && <>
            <span className="c6-keys">Enter ↓ · Shift + Enter new line · Tab → · Ctrl + Z undo</span>
            {word && !readOnly && <>
              {receipt && !pending && <span className="c6-receipt" role="status">{receipt}</span>}
              <ActionButton icon="tray-import" size="compact" disabled={pending}
                onClick={()=>openImport('all')}>Import data</ActionButton>
              {normal && <ActionButton icon="insert" size="compact" disabled={pending}
                onClick={()=>setBatch('fill')}>Fill normal results</ActionButton>}
              {suggestions && <ActionButton icon="list" size="compact" disabled={pending}
                onClick={()=>setBatch('review')}>Review suggestions</ActionButton>}
            </>}
          </>}
        </div>}
        {comparison.uncertain && <div className="c6-warning" role="alert">Word rows differ or cannot be matched uniquely. Unmatched steps show the plan only.</div>}
        {batch && edits && word && <WorksheetBatch edits={edits} plan={plan} group={group}
          word={word} blocked={blocked} initial={batch} pending={!!disabled || pending} close={closeBatch}/>}
        {importing && selected && edits && <MeasurementImport project={projectId} matrix={plan.matrix_id}
          step={selected} stepOnly={importMode==='step'} close={closeImport}
          snapshot={failed=>edits.importSnapshot(failed)} disabled={!!disabled || edits.snapshotBusy}/>}
        <div hidden={importing} className="c6-editor">
        <WorksheetTools key={activeKey+batch} batchOpen={!!batch || importing}
          measurements={measurementFor(activeKey)} openImport={pending?undefined:()=>openImport('step')} writeLocked={writeLocked}
          match={active} group={group.id} word={word} edits={edits}
          disabled={disabled} blocked={blocked.has(activeKey)} entry={current}/>
        <div className="c6-scroll" ref={table} key={group.id}>
          <table aria-label={'Test results for '+group.label}>
            <TableHeader headers={comparison.headers}/>
            <tbody>{comparison.rows.map((match,index)=>{
              const key=rowKey(identify(group.id,match));
              return <WorksheetRow key={index} match={match} group={group.id} word={word} edits={edits}
                entry={entries.get(key)} measurements={measurementFor(key)} blocked={blocked.has(key)} selected={match===active}
                select={select} disabled={disabled} writeLocked={writeLocked}/>;
            })}</tbody>
          </table>
        </div>
        {comparison.uncertain && <OriginalTables key={'source:'+group.id} groups={comparison.sources}/>}
        {comparison.extra.length>0 && <details className="c6-original c6-warning">
          <summary>Word tables outside this Matrix · {comparison.extra.length}</summary>
          <OriginalTables groups={comparison.extra}/>
        </details>}
        </div>
      </>}
    </div>
  </section>;
}

function OriginalTables({groups}: {groups: WordGroup[]}) {
  return <>{groups.map((source,index) =>
    <details key={index} className="c6-original"><summary>Original Word table · {source.label} · {index+1}</summary>
      <div className="c6-scroll"><table><TableHeader headers={source.headers}/>
        <tbody>{source.rows.map((row,j) => <tr key={j}>{row.map((value,k) => <td key={k}>{value}</td>)}</tr>)}</tbody>
      </table></div>
    </details>)}</>;
}

function TableHeader({headers}: {headers: string[]}) {
  return <thead><tr>{headers.map((label,i) => <th key={i} scope="col">{label}</th>)}</tr></thead>;
}
