import {TestedCell,useQuickStatus} from './TestedProgress';
import {CellInput,comments} from './WorksheetInput';
import {quickHints,quickSource,canWithdraw,type Field} from './worksheetQuick';
import {resultState} from './worksheetState';
import {memo, useLayoutEffect, useRef, useState} from 'react';
import type {WorksheetBodyReceipt,Outcome, WorksheetIdentity, WorksheetWord, WorksheetMeasurement} from '../../api/resultsWorksheet';
import {ActionButton, IconButton} from '../../components/common/Actions';
import {useInternalReport} from './reportContentMode';
import {WordIndicator, WorksheetRowReview, type DocumentState} from './WorksheetRowReview';
import {WorksheetLeader, useWorksheetLeader} from './WorksheetLeader';
import type {compareGroup} from './worksheetComparison';
import {candidateOnly,conflictLocked,rowKey, type Entry, type Row, type WorksheetEdits} from './worksheetEdits';

type Match = ReturnType<typeof compareGroup>['rows'][number];
export function identify(group:string,match:Match):WorksheetIdentity {
  return {group_id:group,row_id:match.step.row_id,step_token:match.step.token};
}
export function original(group:string,match:Match,word?:WorksheetWord):Row {
  const [result,comment]=match.values.slice(4);
  return {...identify(group,match),basis:word?.basis ?? '',base_result:result,base_comment:comment,
    result,comment,observation:'',
    ...(match.step.qualitative && !result && !comment ? {observation_mode:'result' as const} : {})};
}
const labels:Record<Outcome,string>={pass:'Pass',fail:'Fail',not_applicable:'N/A',pending:'Pending'};
function localTime(iso:string) {
  const date=new Date(iso);
  return Number.isFinite(date.valueOf()) ? date.toLocaleString(undefined,{dateStyle:'short',timeStyle:'short'}) : iso;
}
function previousLabel(prior:NonNullable<ReturnType<WorksheetEdits['previousConfirmation']>>) {
  const {decision,version,result,comment,observation,requirement,condition}=prior;
  return [
    'Previous confirmation · v'+version,labels[decision.outcome],decision.confirmed_by,localTime(decision.confirmed_at),
    'Result · '+(result || '(blank)'),'Comment · '+(comment || '(blank)'),
    observation && observation!==result && 'Observation · '+observation,
    requirement && 'Requirement · '+requirement,condition && 'Condition · '+condition,
    'This confirmation does not apply to the current input.',
  ].filter(Boolean).join(' · ');
}
function blockedDecision(step:Match['step'],outcome?:string) {
  return !!step.execution_issue && (outcome==='pass' || outcome==='fail');
}
function outcome(entry?:Entry) {
  if (entry?.status) return entry.saved?.decision ? 'Review again' : '';
  return entry?.saved?.decision ? labels[entry.saved.decision.outcome] : '';
}
export type WorksheetContext = {
  match:Match; group:string; word?:WorksheetWord; edits?:WorksheetEdits; disabled?:boolean;
  measurements?:WorksheetMeasurement; entry?:Entry; blocked:boolean; writeLocked?:boolean;
  readback?:WorksheetBodyReceipt;
};
type Common=WorksheetContext;
export function context({match,group,word,edits,disabled,entry,blocked,writeLocked,readback}:Common) {
  const base=original(group,match,word);
  const raw=entry?.value ?? base;
  // Legacy independent observations stay independent even if the wording happens to match.
  const value=match.step.qualitative && !raw.observation_mode && !raw.observation && (!entry || (!raw.base_result && !raw.base_comment))
    ? {...raw,observation_mode:'result' as const} : raw;
  const stale=!!entry && (value.basis!==base.basis || value.base_result!==base.result || value.base_comment!==base.comment);
  const allowed=!!(edits?.data.editable && !disabled && word?.basis && word.status!=='unavailable' && !match.unmatched);
  const locked=writeLocked || entry?.needsRefresh || stale || entry?.status==='confirming' || conflictLocked(entry);
  const verifiedRise=entry?.saved?.temperature_basis && entry.saved.tested_confirmation &&
    entry.saved.temperature_basis.matrix_id===word?.matrix_id && entry.saved.decision?.outcome==='pass' &&
    !entry.status && !entry.saved.quick_issue && !entry.saved.retest_review && !entry.saved.word_reason &&
    !match.step.execution_issue && !match.differences.includes(3) && entry.saved.word_state!=='outdated';
  const review=!word?.basis || stale || (blocked && !verifiedRise) || match.unmatched || match.differences.includes(2) ||
    entry?.saved?.body_basis_review || readback?.body_basis_review;
  // A verified Word receipt can carry renumbered figure references. Present
  // those exact cells while keeping the original signed values for withdrawal.
  const written=word?.status==='current' && entry && (entry.saved?.body_written || resultState(entry.saved).written) &&
    !entry.status && !entry.needsRefresh && !stale && !match.unmatched && !match.differences.includes(2);
  // Specialist projections and older, unchosen suggestions are only hints.
  // Editing a single column must never adopt the other projected value.
  const candidate=entry && !entry.status && !stale && !entry.needsRefresh && candidateOnly(entry.saved) ? entry.saved : undefined;
  const shown=written || candidate ? {...value,result:base.result,comment:base.comment,
    observation:value.observation_mode==='result' ? base.result : value.observation} : value;
  return {base,value:shown,candidate,stale,allowed,locked,review,written,key:rowKey(base)};
}
export const WorksheetRow=memo(function WorksheetRow(props:Common & {
  headers:string[]; selected:boolean; select:(match:Match)=>void; quick?:boolean;
  inline?:'withdraw'|'source'; closeInline:()=>void; withdraw?:()=>void;
  // Keep row props primitive so editing one cell doesn't invalidate the whole table.
  inspect:(index:number,mode:'review'|'source')=>void; index:number; signed?:boolean; suggest:boolean;
}) {
  const internal=useInternalReport();
  const {match,selected,edits,entry}=props;
  const {step,values,baseline,differences,unmatched}=match;
  const {base,value,candidate,allowed,locked,review,stale,written:inWord}=context(props);
  const actions=useRef<HTMLTableRowElement>(null);
  const measurement=props.measurements;
  const {signed,suggest}=props;
  useLayoutEffect(()=>{
    if (signed && entry?.saved?.decision && !entry.status && !review && !measurement) {
      edits?.rememberConfirmation(entry.saved,step.requirement,step.condition);
    }
  },[signed,entry,review,measurement,edits,step]);
  const prior=edits?.previousConfirmation(rowKey(base),entry);
  const bodyWritten=(!!entry?.saved?.body_written || !!props.readback || !!(inWord && entry?.saved?.quick_issue)) && !stale && !entry?.status && !entry?.needsRefresh && props.word?.status==='current';
  const previous=entry?.saved?.word_state==='outdated' ||
    (entry?.status && (entry.saved?.word_state==='written' || entry.saved?.body_written));
  const fresh=measurement?.status==='confirmed' && measurement.basis===props.word?.basis && !entry?.status &&
    !stale && !unmatched && !differences.includes(2) && !step.execution_issue;
  const decision=entry?.saved?.decision;
  const checkMatrix=step.execution_issue && (!decision || blockedDecision(step,decision.outcome));
  const verdict=checkMatrix?'':review || entry?.saved?.word_state==='conflict' ? (decision?'Review again':'') : outcome(entry);
  const written=!!entry && resultState(entry.saved).written && !!signed && !measurement;
  const manual=!!(values[4] || values[5]) && !written && !bodyWritten && !previous && !unmatched && !measurement && !signed;
  const flag=unmatched || stale || entry?.saved?.word_state==='conflict';
  const conflict=flag || differences.includes(2) || props.word?.status==='changed' ||
    props.word?.status==='unbound' || props.word?.status==='unavailable';
  const status=useQuickStatus(rowKey(base));
  const token=edits?.data.review_token;
  const protectedRow=conflict || differences.includes(3) || props.readback || candidate || measurement ||
    (review && !(status.temperature && props.blocked && !entry?.saved?.body_basis_review));
  const checkingPass=edits?.checkingStep(rowKey(base));
  const hints=protectedRow || checkingPass?{}:quickHints(status,step,entry,value,suggest,token);
  const withdraw=!protectedRow && canWithdraw(entry,status,token);
  const retainedPass=value.comment.trim().toLowerCase()==='pass' && !signed && !fresh && !!entry &&
    (status.temperature || (!!step.normal_result && value.result!==step.normal_result));
  const warning=entry?.quickWarning || (entry?.quick?.field==='retained'?'Review the retained Pass. Edit Comment explicitly before using this result.':'') ||
    entry?.saved?.quick_issue ||
    (entry?.quick?.field==='comment' && !withdraw && !bodyWritten && !signed ?
      'Check Tested and the current evidence before using this Pass.':'') ||
    (retainedPass?'Review the retained Pass against the changed result.':'');
  const adopted=fresh && !!measurement.adopted;
  const documentState:DocumentState=conflict?'conflict':written || adopted?'verified':previous?'previous':bodyWritten?'written':
    fresh?'specialist':manual?'manual':signed?'ready':'none';
  const vacant=(props.word?.status==='none' || props.word?.status==='preparing') && !base.result && !base.comment;
  const closeInline=()=>{
    props.closeInline();
    const target=props.inline==='source' ? actions.current?.querySelector<HTMLElement>('.c6-document')
      : actions.current?.closest('.c6-editor')?.querySelector<HTMLElement>('[data-sign-step]');
    target?.focus();
  };
  return <><tr ref={actions} data-step-row="" data-step-index={props.index} data-outcome={fresh?labels[measurement.outcome]:signed || signed===undefined?verdict:undefined}
    data-suggested={!!(hints.result || hints.comment || candidate)} data-unconfirmed={status.reviewCurrent || !status.confirmed && !signed && !fresh}
    className={selected?'is-target':undefined} onFocus={()=>props.select(match)}>
    {values.map((text,i)=>{
      const field=i===4?'result':i===5?'comment':undefined;
      const showInput=field && edits && allowed;
      return <td key={i} data-label={props.headers[i]} data-result={i===4?'':undefined} className={showInput?'c6-entry':undefined}
        tabIndex={i===4?-1:undefined}
        aria-label={i===4?'Step '+step.token+' Result':undefined}
        onClick={event=>{if (event.target===event.currentTarget) props.select(match);}}>
        {field && edits && allowed ? <CellInput field={field} value={value} edits={edits} locked={locked}
          quick={!!props.quick} withdraw={withdraw} hint={checkingPass && field==='comment'?'Checking…':candidate?.[field] ?? hints[field]}
          source={hints[field] && !status.temperature && (field==='result' || entry?.quick?.field==='result')?
            quickSource(status,token,field):undefined}/> :
          field && entry && !unmatched && !adopted ? value[field] : text}
        {i===4 && props.word && (selected || conflict || previous || manual) &&
          <WordIndicator state={documentState} token={step.token} vacant={vacant}
            open={props.inline==='source'} toggle={()=>props.inline==='source'?closeInline():props.inspect(props.index,'source')}/>}
        {i===4 && status.roundPending && <span className="c6-difference">Retest required · Check current results</span>}
        {i===4 && previous && <span className="c6-difference">Previous result in {internal?'report':'Word'} · Review again</span>}
        {i===4 && prior && <span className="c6-note">Previous confirmation · v{prior.version}</span>}
        {i===4 && entry?.saved?.word_state==='conflict' && <span className="c6-difference">
          {entry.saved.word_reason || (internal?'Report conflict · Review again':'Word conflict · Review again')}</span>}
        {i===4 && unmatched && <span className="c6-difference">Unmatched</span>}
        {i===5 && measurement && <span className="c6-verdict" title={measurement.source_name}
          data-specialist={fresh}>
          {fresh?<><span className="c6-assist">Measured · {labels[measurement.outcome]}</span>{adopted?'Saved in report':'Not adopted'}</>:'Review data'}
        </span>}
        {i===5 && checkMatrix && !unmatched && <span className="c6-verdict" title={step.execution_issue}>Check Matrix</span>}
        {i===5 && entry?.saved?.revocation && !decision && !previous && <span className="c6-verdict">Withdrawn</span>}
        {i===5 && props.readback?.reported_fail && <span className="c6-verdict">Reported failure</span>}
        {i===5 && manual && !entry && <span className="c6-verdict">{internal?'Original report text':'Word original'}</span>}
        {i===5 && warning && <span className="c6-difference" role="status">{warning}</span>}
        {i===5 && !checkMatrix && candidate?.suggestion_id && !unmatched &&
          <span className="c6-verdict">Suggested draft</span>}
        {i===5 && verdict && <span className={verdict==='Review again' || !value.comment?'c6-verdict':'c6-assist'} data-outcome={verdict}
          title={decision ? decision.confirmed_by+' · '+decision.confirmed_at : undefined}>{verdict==='Review again'?verdict:'Decision · '+verdict}</span>}
        {differences.includes(i) && <details className="c6-difference"><summary>Matrix differs</summary>
          <span>{baseline[i] || '(blank)'}</span></details>}
      </td>;
    })}
    <td className="c6-sign" data-label="Tested">
      <div><TestedCell identity={rowKey(base)} token={step.token}/></div>
    </td>
  </tr>
  {props.inline && props.word && <WorksheetRowReview mode={props.inline} state={documentState}
    base={base} value={value} word={props.word} unmatched={unmatched} version={entry?.status?undefined:entry?.saved?.version}
    suggestedResult={suggest?step.normal_result:undefined}
    confirmation={signed && decision && !measurement && !conflict
      ? labels[decision.outcome]+' · '+decision.confirmed_by+' · '+localTime(decision.confirmed_at)+' · v'+entry?.saved?.version
      : prior ? previousLabel(prior) : undefined}
    close={closeInline} withdraw={props.withdraw}/>}
  </>;
});

function ObservationReview({value,match,locked,ready,entry,edits,onException}:{
  onException:(key?:string)=>void;
  value:Row;match:Match;locked:boolean;ready:boolean;entry?:Entry;edits:WorksheetEdits;
}) {
  const leader=useWorksheetLeader(entry?.message);
  const review=useRef<HTMLDivElement>(null);
  useLayoutEffect(()=>{review.current?.scrollIntoView?.({block:'nearest'});},[]);
  const [choice,choose]=useState<Outcome|''>('');
  const [separate,showSeparate]=useState(false);
  const key=rowKey(value);
  const follows=value.observation_mode==='result';
  const reason=choice==='pending' || choice==='not_applicable';
  const blocked=(id:string)=>blockedDecision(match.step,id);
  const independent=!follows || separate || reason;
  // An unsubmitted exception must not be converted to a routine Pass by a header click.
  const hasException=separate || (!!choice && choice!=='pass');
  useLayoutEffect(()=>{
    if (!hasException) return;
    onException(key);
    return ()=>onException();
  },[key,hasException,onException]);
  const observation=independent ? (follows?'':value.observation) : value.result;
  const status=entry?.status;
  const confirming=status==='confirming';
  return <div className="c6-review" ref={review}>
    <div className="c6-criteria">
      <strong>Requirement</strong> {match.step.requirement || 'Not specified'}
      {match.step.condition && <> · <strong>Condition</strong> {match.step.condition}</>}
      {match.step.sample_note && <> · <strong>Sample note</strong> {match.step.sample_note}</>}
      {match.step.method && <> · <strong>Method</strong> {match.step.method}</>}
      {match.step.execution_issue && match.differences.includes(3) &&
        <> · <strong>Matrix description</strong> {match.step.description}</>}
    </div>
    {independent ? <>
      <label className="c6-observation">{reason?'Reason for decision':'Actual observation'}
        <textarea aria-label="Actual observation" placeholder={reason?'Explain this decision':'Describe the observed outcome'}
          rows={2} value={observation} disabled={locked} maxLength={16384}
          onChange={event=>edits.change({...value,observation:event.target.value,observation_mode:'separate'})}
          onCompositionStart={()=>edits.compose(key,true)} onCompositionEnd={()=>edits.compose(key,false)}
          onBlur={()=>{edits.compose(key,false);edits.flush(key);}}/>
      </label>
      {!reason && <ActionButton icon="undo" size="compact" disabled={locked}
        onClick={()=>{
          showSeparate(false);
          if (!follows) edits.change({...value,observation:value.result,observation_mode:'result'});
        }}>{follows?'Cancel':'Replace with Result'}</ActionButton>}
    </> : <div className="c6-follow">
      <span>Observation follows Result</span>
      <ActionButton icon="edit" size="compact" variant="quiet" disabled={locked}
        onClick={()=>showSeparate(true)}>Separate observation</ActionButton>
    </div>}
    <label>Decision<select aria-label="Decision" value={choice} disabled={locked}
      onChange={event=>choose(event.target.value as Outcome|'')}>
      <option value="">Select…</option>
      {Object.entries(labels).map(([id,label])=><option key={id} value={id} disabled={blocked(id)}>{label}</option>)}
    </select></label>
    <WorksheetLeader leader={leader} locked={locked}/>
    <ActionButton icon="save" variant="primary" size="compact" busy={confirming}
      disabled={!ready || !choice || blocked(choice) || !leader.signer || !observation.trim() ||
        status==='failed' || status==='saving' || (!status && entry?.saved?.decision?.outcome===choice)}
      onClick={()=>{if (choice && !blocked(choice) && leader.signer) {
        edits.confirm({...value,observation},choice,leader.signer);
        choose('');
      }}}>Confirm observation</ActionButton>
  </div>;
}

export function WorksheetTools(props:Common & {batchOpen:boolean;openImport?:()=>void;signable:boolean;full:boolean;toggleFull:()=>void;
  basis?:React.ReactNode;
  onException:(key?:string)=>void;
  confirm?:{signed:boolean;disabled:boolean;act:()=>void};
  open?:{mode:'withdraw'|'review'|'source'};closeDetail:()=>void;openEvidence?:()=>void;}) {
  const internal=useInternalReport();
  const {edits,entry,match,blocked}=props;
  const {value,key,base,locked,review,allowed,stale}=context(props);
  const quickStatus=useQuickStatus(key);
  const [reviewing,expand]=useState(false);
  const expanded=reviewing || props.open?.mode==='review';
  const [shortcut,remember]=useState<{before:Row;after:Row}>();
  function replace(field:Field,text:string) {
    if (!text || !edits || value[field]===text) return;
    edits.editCell(value,field,text,{menu:true,
      withdraw:field==='result' && !review && !props.readback && canWithdraw(entry,quickStatus,edits.data.review_token)});
    const after=edits.snapshot.get(key)?.value;
    if (after) remember({before:value,after});
  }
  const pending=entry?.status;
  const decision=entry?.saved?.decision;
  const prior=edits?.previousConfirmation(key,entry);
  const ready=allowed && props.word?.status!=='saved_content' && !locked && !review &&
    match.step.qualitative && !props.batchOpen;
  const status=entry?.status;
  const latest=entry?.latest;
  const note=blocked && !props.measurements?'Professional data linked. Check the source in Step evidence and '+(internal?'report':'Word')+' differences.':
    match.differences.includes(2)?'Requirements differ. Check the Matrix and '+(internal?'report':'Word')+' before confirming.':
    entry?.saved?.body_basis_review || props.readback?.body_basis_review?'Check test conditions and sample coverage before confirming.':'';
  const blank=!(value.result || value.observation || value.base_result || value.base_comment ||
    decision || entry?.saved?.revocation || entry?.saved?.suggestion_id);
  const defer=blank && ready && props.signable && !value.comment;
  const clearPending=blank && ready && !match.step.execution_issue && match.step.normal_result &&
    value.comment==='Pending' && value.observation_mode==='result' && !match.differences.includes(3);
  if (!edits) return null;
  return <>
    {!props.batchOpen && <div className="c6-tools">
      <span className="c6-step-name"><strong>Step {match.step.token} · {match.step.test}</strong>
        {!expanded && match.step.condition && <span>{match.step.condition}</span>}
      </span>
      {(defer || clearPending) && <ActionButton size="compact" icon={clearPending?'undo':'clock'} variant="quiet"
        disabled={!!status} onClick={()=>edits.change({...value,comment:clearPending?'':'Pending'})}>
        {clearPending?'Clear pending':'Pending'}</ActionButton>}
      <ActionButton size="compact" icon="columns" className="c6-width" onClick={props.toggleFull}>
        {props.full?'Compact':'Full table'}</ActionButton>
      {(!!match.step.metrics?.length || props.measurements) && allowed && <ActionButton size="compact" icon="tray-import"
        disabled={locked || !props.openImport} onClick={props.openImport}>
        {props.measurements?'Review data':'Import for step'} · {match.step.token}
      </ActionButton>}
      {allowed && props.confirm && <ActionButton data-sign-step="" icon={props.confirm.signed?'undo':'check'} size="compact"
        variant="quiet" disabled={locked || props.confirm.disabled} onClick={props.confirm.act}>
        {props.confirm.signed?'Withdraw confirmation for step ':'Confirm step '}{match.step.token}
      </ActionButton>}
      {allowed && match.step.qualitative && !review &&
        <ActionButton icon="edit" size="compact" variant="quiet"
          aria-expanded={expanded} disabled={locked} onClick={()=>{props.closeDetail();expand(!expanded);}}>
          {expanded?'Close review':'Review step'}
        </ActionButton>}
      {props.basis}
      {allowed && !match.step.qualitative && !match.step.metrics?.length && !blocked && !props.measurements &&
        <span className="c6-note">Check test criteria before engineering review.</span>}
      {props.openEvidence && <ActionButton icon="list" variant="quiet" size="compact"
        onClick={props.openEvidence}>Evidence</ActionButton>}
      {expanded && <div className="c6-tools c6-choices">
      {allowed && !locked && shortcut && value.result===shortcut.after.result &&
        value.comment===shortcut.after.comment && value.observation===shortcut.after.observation &&
        value.observation_mode===shortcut.after.observation_mode &&
        <IconButton label="Undo quick selection" icon="undo" onClick={()=>{
          edits.change(shortcut.before);
          remember(undefined);
        }}/>}
      {ready && <select aria-label="Insert observation wording" value="" onChange={event=>{
        replace('result',event.target.value);
      }}>
        <option value="">Insert wording…</option>
        {(match.step.wordings ?? ['No detriment','No damage','No visible damage']).map(text=>
          <option key={text}>{text}</option>)}
      </select>}
      {allowed && !locked && <select aria-label="Set report comment" value="" onChange={event=>{
        replace('comment',event.target.value);
      }}>
        <option value="">Comment…</option>{comments.map(text=><option key={text}>{text}</option>)}
      </select>}
      </div>}
    </div>}
    {!props.batchOpen && expanded && props.open?.mode!=='source' && (base.result || base.comment || prior) &&
      <div className="c6-source" role="region" aria-label={internal?'Compare report':'Compare Word'}>
        <span>{internal?'Saved report':'Word original'} · {base.result || '(blank)'} · {base.comment || '(blank)'}</span>
        <span>Worksheet · {value.result || '(blank)'} · {value.comment || '(blank)'}</span>
        {entry?.saved && <span>v{entry.saved.version}</span>}
        <span>{props.word?.file_name}</span>
        {prior && <span className="c6-difference">{previousLabel(prior)}</span>}
      </div>}
    {!props.batchOpen && props.measurements && <div className="c6-note">
      {props.measurements.source_name} · {props.measurements.summary}
      {props.measurements.basis===props.word?.basis && props.measurements.status==='confirmed' && !pending && !stale ?
        ' · '+props.measurements.confirmed_by+' · '+localTime(props.measurements.confirmed_at):internal?' · Check source and report':' · Check source and Word'}
    </div>}
    {note && <div className="c6-note">{note}</div>}
    {!props.batchOpen && match.step.execution_issue && <div className="c6-warning" role="status">
      {match.step.execution_issue}
    </div>}
    {expanded && props.open?.mode!=='source' && decision && !pending && !review && entry?.saved?.word_state!=='conflict' && !blockedDecision(match.step,decision.outcome) && <div className="c6-note">
      {labels[decision.outcome]} · {decision.confirmed_by} · {localTime(decision.confirmed_at)} · {value.observation} · v{entry?.saved?.version}
    </div>}
    {expanded && !props.batchOpen && allowed && !review &&
      <ObservationReview value={value} match={match} locked={locked} ready={ready} entry={entry} edits={edits}
        onException={props.onException}/>}
    {stale && <div className="c6-warning" role="alert">
      {internal?'The saved report':'Word'} has changed. Compare both versions before using the draft. No decision is carried over.
      <div>Previous {internal?'report':'Word'} · {value.base_result || '(blank)'} · {value.base_comment || '(blank)'}</div>
      <div>Current {internal?'report':'Word'} · {base.result || '(blank)'} · {base.comment || '(blank)'}</div>
      <div>Draft · {value.result} · {value.comment} · {value.observation}</div>
      {allowed && !entry?.needsRefresh && (!status || status==='failed') && <ActionButton icon="file" size="compact" disabled={props.writeLocked} onClick={()=>edits.change(base)}>
        Use current {internal?'report':'Word'}</ActionButton>}
      {allowed && !entry?.needsRefresh && (!status || status==='failed') && <ActionButton icon="refresh" size="compact" disabled={props.writeLocked} onClick={()=>
        edits.change({...base,result:value.result,comment:value.comment,observation:value.observation,
          observation_mode:value.observation_mode ?? 'separate'})}>
        Keep draft against this {internal?'report':'Word'}</ActionButton>}
    </div>}
    {entry && (status==='conflict' || status==='failed' || status==='rejected') && <div role="alert" className="c6-warning">
      {entry.message}
      {latest && <>
        <div>My input · {value.result} · {value.comment} · {value.observation}</div>
        <div>Latest v{latest.version} · {latest.result} · {latest.comment} · {latest.observation} {latest.decision && '· '+labels[latest.decision.outcome]+' · '+latest.decision.confirmed_by}</div>
        <ActionButton size="compact" icon="refresh" onClick={()=>edits.discard(key)}>Use latest</ActionButton>
        {latest.basis===value.basis && !stale && allowed &&
          <ActionButton size="compact" icon="save" onClick={()=>edits.keepMine(key)}>Save mine as new draft</ActionButton>}
      </>}
      {status==='failed' && allowed && !stale && <ActionButton icon="refresh" size="compact"
        onClick={()=>edits.retry(key)}>{entry.retry && 'outcome' in entry.retry?'Retry confirmation':'Retry save'}</ActionButton>}
      {!latest && entry.compareDraft && <ActionButton size="compact" icon="refresh"
        disabled={props.writeLocked || entry.checkingDraft} onClick={()=>void edits.compareLatest(key)}>Compare latest draft</ActionButton>}
      {!latest && <ActionButton size="compact" icon="undo" onClick={()=>edits.discard(key)}>Discard local changes</ActionButton>}
    </div>}
  </>;
}
