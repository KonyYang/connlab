import {useCallback, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {createPortal} from 'react-dom';
import {useWorksheetAdoption, type ReportSave} from './useWorksheetAdoption';
import {useWorksheetLeader} from './WorksheetLeader';
import {groupTargets} from './worksheetConfirmations';
import {WorksheetConfirm} from './WorksheetConfirm';
import type {Outcome, WorksheetGroup, WorksheetRow as Step, WordGroup} from '../../api/resultsWorksheet';
import {ActionBar, ActionButton} from '../../components/common/Actions';
import {UiIcon} from '../../components/common/UiIcon';
import type {StepLink} from './stepLink';
import {compareGroup, locateTarget} from './worksheetComparison';
import {initialStep, rememberStep, useWorksheet} from './useWorksheet';
import {rowKey, type Entry} from './worksheetEdits';
import {identify, WorksheetRow, WorksheetTools} from './WorksheetCells';
import {BatchNotice, WorksheetBatch} from './WorksheetBatch';
import {ResultPhotos, type ResultPhotoEditor} from './ResultPhotos';
import {MeasurementImport} from './MeasurementImport';
import './resultsWorksheet.css';

type Props = {
  projectId:string; target:StepLink|null; reportSave?:ReportSave; reportRevision?:number|string; matrixId?:string; disabled?:boolean;
  onPendingChange?:(pending:boolean)=>void; onStepChange?:(step:StepLink, group:WorksheetGroup)=>void;
  startAtTarget?:boolean;
  photoEditor?:ResultPhotoEditor;
};
export default function ResultsWorksheet(props:Props) {
  const [attempt,retry]=useState(0);
  return <Sheet key={JSON.stringify([props.projectId,props.matrixId,props.target,props.reportRevision,attempt])}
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
function Sheet({projectId,matrixId,target,startAtTarget,retry,onStepChange,onPendingChange,disabled,reportSave,photoEditor}: Props & {retry:()=>void}) {
  const [origin]=useState(target);
  const {plan,word,error,edits,entries}=useWorksheet(projectId,origin,matrixId);
  const [chosen,choose]=useState<StepLink>();
  const [restorePhotos]=useState(photoEditor?.photos.draft?.id);
  // An explicit chapter issue jump takes precedence over an earlier visit to the same link.
  const initial=useMemo(()=>{
    if (!plan) return;
    const previous=startAtTarget && origin ? origin : initialStep(plan,origin);
    const restored=restorePhotos && restorePhotos!==previous?.group && plan.groups.find(item=>item.id===restorePhotos);
    if (!restored || !restored.rows.length) return previous;
    const row=restored.rows[0];
    return {projectId,matrix:plan.matrix_id,group:restored.id,row:row.row_id,token:row.token};
  },[plan,origin,startAtTarget,restorePhotos,projectId]);
  const selected=chosen ?? initial;
  const location=useMemo(()=>plan && locateTarget(plan,selected ?? null),[plan,selected]);
  const group=location?.group;
  const comparison=useMemo(()=>plan && group && compareGroup(plan,group,word),[plan,group,word]);
  const active=comparison?.rows.find(row=>row.step===location?.row);
  const activeKey=group && active && rowKey(identify(group.id,active));
  const current=activeKey?entries.get(activeKey):undefined;
  const confirmed=current?.saved?.word_state!=='conflict' && !!current?.saved?.decision && !!word?.basis && current.value.basis===word.basis &&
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
  const writeLocked=importing || !!(edits?.applying || edits?.batchBusy || edits?.batchRetryable || edits?.snapshotBusy);
  const adoption=useWorksheetAdoption(edits,entries,unsaved || writeLocked,retry,reportSave);
  const {approval,projection}=adoption;
  const leader=useWorksheetLeader(edits?.batchIssue);
  const targets=useMemo(()=>group && comparison && word && edits?.data.adoption && groupTargets(
    group,comparison,word,projection,blocked,key=>{
      const evidence=measurementFor(key);
      return evidence?.status==='confirmed' && evidence.outcome!=='pending';
    }),[group,comparison,word,projection,edits,blocked,measurements]);
  const pending=unsaved || writeLocked || adoption.refresh;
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
    if (!plan || !selected || !group) return;
    rememberStep(plan,origin,selected);
    callbacks.current.onStepChange?.(selected,group);
  },[plan,selected,origin,group]);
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
  const importAvailable=group?.rows.some(row=>row.metrics?.length) ||
    edits?.data.measurements?.some(item=>item.group_id===group?.id);
  const readOnly=word && (adoption.applied || !word.basis || !edits?.data.editable || disabled);
  const groupTitle=group && (/^group\s/i.test(group.label)?group.label:'Group '+group.label);
  const canSign=!!(edits && !readOnly && !pending && !batch && !adoption.stale && !adoption.applied && leader.signer);
  const sign=useCallback((index:number)=>{
    const target=targets?.[index];
    if (!canSign || !edits || !target || target.reason || edits.snapshot!==entries) return;
    if (target.signed) void edits.batch('revoke',[target.current],leader.signer);
    else if (target.proposal) void edits.batch('accept',[target.proposal],leader.signer);
  },[canSign,leader.signer,entries,edits,targets]);
  const needsWord=state==='none' || state==='preparing';
  const saveBlocked=!!(readOnly || pending || batch || adoption.stale || needsWord || state!=='current' || !approval?.can_save || !approval.token || reportSave?.blocked);
  const saveButton=<ActionButton icon="save" aria-label="Save report" type="button"
    disabled={saveBlocked} variant={saveBlocked?'secondary':'primary'} busy={edits?.applying}
    title={reportSave?.blocked || approval?.message || 'Write confirmed results to Word'}
    onClick={()=>{if (!saveBlocked) void adoption.save();}}>Save report</ActionButton>;
  const feedback=reportSave?.blocked || (adoption.refresh?'Checking results…':approval &&
    (needsWord && approval.ready ? 'Create report to write confirmed results' :
    approval.ready && approval.can_save?approval.ready+' ready to write':
    approval.ready && approval.message?approval.message:
    approval.outdated?'Previous results in Word · Review again':
    approval.conflicts?'Review Word differences before saving':
    approval.written?approval.written+' written to Word':approval.message || 'Confirm a result first.'));
  return <section className="c6-page" aria-label="Chapter 6 · Test Results">
    <div className="c6-sheet" data-worksheet="" data-word-state={state} data-batch-busy={!!edits?.batchBusy}>
      <div className="c6-title">
        {plan && <span>Matrix Rev.{plan.revision}</span>}
        {word && <span className="c6-source"><UiIcon name={word.groups.length?'file':'grid'}/>
          {state==='none'?'No project Word report':state==='preparing'?'No published Word report':
            word.groups.length?'Word text · '+word.file_name:'Matrix plan only'}</span>}
        {readOnly ? <span className="c6-readonly"><UiIcon name="lock"/>Read only</span> :
          word && <span className="c6-state">
            <span className="c6-status" role="status" data-error={!!problem}>{edits?.batchBusy?'Saving batch…':label}</span>
            {current?.saved && <span>v{current.saved.version}</span>}
            {edits?.data.adoption ? <span>{feedback}</span> : <span>Word unchanged</span>}
            {approval?.ready && !approval.can_save && state==='current' ?
              <ActionButton icon="refresh" size="compact" disabled={pending} onClick={retry}>Recheck Word</ActionButton> : null}
            {edits?.data.adoption && !reportSave && !needsWord && saveButton}
          </span>}
      </div>
      {reportSave?.slot && word && createPortal(saveButton,reportSave.slot)}
      {approval && approval.ready>0 && approval.can_save && (approval.outdated>0 || approval.conflicts>0) &&
        <div className="c6-warning" role="status">Only confirmed changes will be saved.
          {' '}{approval.outdated+approval.conflicts} steps need review. Existing Word text will be kept.</div>}
      {state==='changed' && edits?.data.adoption && <div className="c6-warning" role="alert">
        Word changed outside ConnLab. Check the current Word file before saving.
      </div>}
      {adoption.issue && <div className="c6-warning" role="alert">{adoption.issue}
        {!adoption.applied && <ActionButton icon="refresh" size="compact" disabled={pending} onClick={retry}>Recheck project</ActionButton>}
      </div>}
      {error && <div role="alert" className="c6-warning">{error}
        <ActionButton size="compact" icon="refresh" onClick={retry}>Retry</ActionButton></div>}
      {!plan && !error && <div role="status">Loading test results…</div>}
      {plan && group && comparison && active && activeKey && <>
        {!importing && <ActionBar className="c6-groups" label="Result groups">
          {plan.groups.map(g=><button type="button" key={g.id} ref={g===group?tab:undefined}
            disabled={importing || !g.rows.length || !!photoEditor?.photos.dirty} aria-pressed={g===group} onClick={()=>{if(g!==group) selectStep(g,g.rows[0]);}}>{g.label}</button>)}
        </ActionBar>}
        {state==='loading' && <div role="status" className="c6-note">Matrix plan · Checking Word and drafts…</div>}
        {word?.notice && <div className={state==='changed'||state==='unavailable'||state==='unbound'?'c6-warning':'c6-note'}>{word.notice}</div>}
        {edits && <BatchNotice edits={edits} plan={plan} unsaved={unsaved || importing || !!edits.applying} retry={retry}/>}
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
          {targets && edits && !batch && !readOnly && groupTitle ?
            <WorksheetConfirm group={groupTitle} items={targets} leader={leader} disabled={pending || adoption.stale || adoption.applied}
              accept={rows=>{if (canSign && edits.snapshot===entries) void edits.batch('accept',rows,leader.signer);}}
              locate={index=>{
                selectStep(group,group.rows[index]);
                const row=table.current?.querySelectorAll('tbody tr')[index];
                row?.scrollIntoView?.({block:'nearest'});
                row?.querySelector<HTMLElement>('textarea:enabled, td[data-result]')?.focus({preventScroll:true});
              }}/> : <span>{group.rows.length} {group.rows.length===1?'step':'steps'}</span>}
          {!batch && <>
            {!targets && <span className="c6-keys">Enter ↓ · Shift + Enter new line · Tab → · Ctrl + Z undo</span>}
            {word && !readOnly && <>
              {receipt && !pending && <span className="c6-receipt" role="status">{receipt}</span>}
              {importAvailable && <ActionButton icon="tray-import" size="compact" disabled={pending}
                onClick={()=>openImport('all')}>Import data</ActionButton>}
              {normal && <ActionButton icon="insert" size="compact" disabled={pending}
                onClick={()=>setBatch('fill')}>Fill normal results</ActionButton>}
              {suggestions && <ActionButton icon="list" size="compact" disabled={pending}
                onClick={()=>setBatch('review')}>Review suggestions</ActionButton>}
            </>}
          </>}
        </div>}
        {[...new Set(group.rows.map(row=>row.condition_review).filter(Boolean))].map(note=>
          <div key={note} className="c6-warning" role="status">{note}</div>)}
        {comparison.uncertain && <div className="c6-warning" role="alert">Word rows differ or cannot be matched uniquely. Unmatched steps show the plan only.</div>}
        {batch && edits && word && <WorksheetBatch edits={edits} plan={plan} group={group}
          word={word} blocked={blocked} initial={batch} pending={!!disabled || pending} close={closeBatch}/>}
        {importing && selected && edits && <MeasurementImport project={projectId} matrix={plan.matrix_id}
          step={selected} stepOnly={importMode==='step'} close={closeImport}
          snapshot={failed=>edits.importSnapshot(failed)} disabled={!!disabled || edits.snapshotBusy}/>}
        <div hidden={importing} className="c6-editor">
        <WorksheetTools key={activeKey+batch} batchOpen={!!batch || importing}
          measurements={measurementFor(activeKey)} openImport={pending?undefined:()=>openImport('step')} writeLocked={writeLocked || adoption.applied}
          match={active} group={group.id} word={word} edits={edits}
          disabled={disabled} blocked={blocked.has(activeKey)} entry={projection.get(activeKey)}/>
        <div className="c6-scroll" ref={table} key={group.id}>
          <table aria-label={'Test results for '+group.label}>
            <TableHeader headers={comparison.headers}/>
            <tbody>{comparison.rows.map((match,index)=>{
              const key=rowKey(identify(group.id,match));
              return <WorksheetRow key={index} match={match} group={group.id} word={word} edits={edits}
                entry={projection.get(key)} measurements={measurementFor(key)} blocked={blocked.has(key)} selected={match===active}
                index={index} signed={targets?.[index]?.signed} reason={targets?.[index]?.reason}
                suggest={!!targets?.[index]?.proposal} sign={canSign?sign:undefined}
                select={select} disabled={disabled} writeLocked={writeLocked || adoption.applied}/>;
            })}</tbody>
          </table>
        </div>
        {photoEditor && word && <ResultPhotos editor={photoEditor} group={group}
          locked={!!(pending || batch || readOnly || adoption.stale || !['current','preparing'].includes(state))}/>}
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
