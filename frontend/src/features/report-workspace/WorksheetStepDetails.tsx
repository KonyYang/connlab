import {stepNumber} from './reportStepPlan';
import {useLayoutEffect,useRef,useState,type ReactNode} from 'react';
import {ActionButton,IconButton} from '../../components/common/Actions';
import type {Outcome,WorksheetMeasurement,WorksheetRow} from '../../api/resultsWorksheet';
import type {StepLink} from './stepLink';
import {rowKey,type Entry,type Row,type WorksheetEdits} from './worksheetEdits';
import {decisionFor,readingMatches} from './worksheetCurrent';
import type {ReviewOutcome} from '../../api/tested';
import {isExclusionMarker} from './worksheetReplies';
import {TemperatureSources} from './StepReportEvidence';
import {HistoricalDecision} from './HistoricalDecision';
import {pendingRetestLabel,useTestedStep} from './TestedProgress';

const labels:Record<Outcome,string>={pass:'Pass',fail:'Fail',not_applicable:'N/A',pending:'Pending'};
const valueOrBlank=(text:string)=>text||'(blank)';

type Props={
  planActions?:ReactNode;showSources?:boolean;
  step:WorksheetRow; link:StepLink; base:Row; value:Row; edits:WorksheetEdits; entry?:Entry;
  measurement?:WorksheetMeasurement;
  editable:boolean; stale:boolean; signed:boolean; applicability?:boolean; showReason?:boolean;
  sources?:(step:StepLink)=>ReactNode; openData?:(step:StepLink)=>void;
  openMeasurement?:()=>void; openEvidence?:()=>void;
  close:()=>void; onReviewBasis?:()=>void;
  manualReview?:ReactNode;
};

function Comparison({value,other,latest=false}:{value:Row;other:Row;latest?:boolean}) {
  const fields=(['result','comment','observation','customer_exemption'] as const).filter(field=>
    value[field]!==other[field] && (field!=='observation' || value.observation_mode==='separate' || other.observation_mode==='separate'));
  if (!fields.length) return null;
  return <dl className="c6-compare-fields">
    {fields.map(field=><div key={field}>
      <dt>{{result:'Result',comment:'Comment',observation:'Observation',customer_exemption:'Customer exemption'}[field]}</dt>
      <dd><span>My input</span><bdi>{valueOrBlank(value[field] ?? '')}</bdi></dd>
      <dd><span>{latest?'Saved value':'Current report'}</span><bdi>{valueOrBlank(other[field] ?? '')}</bdi></dd>
    </div>)}
  </dl>;
}

function ResolveEntry({entry,edits,value,base,stale}:{entry:Entry;edits:WorksheetEdits;value:Row;base:Row;stale:boolean}) {
  const key=rowKey(value);
  const {latest,status}=entry;
  if (latest) return <>
    <Comparison value={value} other={entry.savedChoice ?? latest} latest/>
    {entry.retry?.applicability && <dl className="c6-compare-fields"><div>
      <dt>Applicability</dt>
      <dd><span>My input</span><bdi>{entry.retry.applicability==='exclude'?entry.retry.exclusion_reason:'Restore applicability'}</bdi></dd>
      <dd><span>Saved value</span><bdi>{latest.excluded_from_execution || latest.decision?.outcome==='not_applicable'
        ? latest.exclusion_reason || latest.observation || 'N/A' : 'Applicable'}</bdi></dd>
    </div></dl>}
    {latest.decision && <div>{labels[latest.decision.outcome]} · {latest.decision.confirmed_by}</div>}
    <div className="c6-direct-actions">
      <ActionButton size="compact" icon="refresh" onClick={()=>edits.discard(key)}>Use saved value</ActionButton>
      {!stale && latest.basis===value.basis && !entry.uncertainWrite && !entry.retry?.applicability &&
        !latest.excluded_from_execution &&
        <ActionButton size="compact" icon="save" onClick={()=>edits.keepMine(key)}>Keep my input</ActionButton>}
    </div>
  </>;
  if (stale) return <>
    <Comparison value={value} other={base}/>
    {entry.saved?.word_reason && <p>{entry.saved.word_reason}</p>}
    <div className="c6-direct-actions">
      <ActionButton icon="refresh" size="compact" onClick={()=>edits.change(base)}>Use current report</ActionButton>
      <ActionButton icon="save" size="compact" onClick={()=>edits.change({...base,result:value.result,
        comment:value.comment,observation:value.observation,observation_mode:value.observation_mode ?? 'separate'})}>
        Keep my input</ActionButton>
    </div>
  </>;
  return <div className="c6-direct-actions">
    {status==='failed' && <ActionButton size="compact" icon="refresh" onClick={()=>edits.retry(key)}>Retry save</ActionButton>}
    {entry.compareDraft && <ActionButton size="compact" icon="refresh" disabled={entry.checkingDraft}
      onClick={()=>void edits.compareLatest(key)}>Compare saved value</ActionButton>}
    {!entry.uncertainWrite && <ActionButton icon="undo" size="compact" onClick={()=>edits.discard(key)}>Discard local changes</ActionButton>}
  </div>;
}

// A completed qualitative retest can require an observation separate from the report wording.
function RetestObservation({step,value,edits,entry}:Pick<Props,'step'|'value'|'edits'|'entry'>) {
  const key=rowKey(value);
  const {review,disabled,status,row}=useTestedStep(key);
  const code=value.comment.trim().toLowerCase().replace(/[.。]+$/,'');
  const suggested=code==='n/a' || code==='not applicable'?'not_applicable':decisionFor(value.comment);
  const [choice,setChoice]=useState<ReviewOutcome|''>('');
  const [separate,expand]=useState(false);
  const decision=choice || suggested;
  const reason=decision==='not_applicable';
  const independent=reason || separate || value.observation_mode==='separate' || !!(value.observation && !value.observation_mode);
  const observation=independent ? (value.observation_mode==='result'?'':value.observation) : value.result;
  const waiting=entry?.status==='saving';
  const incomplete=!!step.execution_issue && !reason;
  if (!review || status.roundPending || !code || ['pending','pending*','on-going'].includes(code)) return null;
  return <div className="c6-review">
    {!suggested && <label>Decision<select aria-label="Decision" value={choice} disabled={disabled}
      onChange={event=>setChoice(event.target.value as ReviewOutcome|'')}>
      <option value="">Select…</option>
      <option value="pass">Pass</option><option value="fail">Fail</option>
    </select></label>}
    {independent?<label className="c6-observation">{reason?'Reason for N/A':'Actual observation'}
      <textarea rows={2} maxLength={16384} value={observation} disabled={disabled && !waiting}
        onChange={event=>edits.change({...value,observation:event.target.value,observation_mode:'separate'})}
        onCompositionStart={()=>edits.compose(key,true)} onCompositionEnd={()=>edits.compose(key,false)}
        onBlur={()=>{edits.compose(key,false);edits.flush(key);}}/>
    </label>:<ActionButton icon="edit" size="compact" variant="quiet" disabled={disabled}
      onClick={()=>expand(true)}>Separate observation</ActionButton>}
    {independent && !reason && <ActionButton icon="undo" size="compact" disabled={disabled} onClick={()=>{
      expand(false);
      if(value.observation_mode!=='result') edits.change({...value,observation_mode:'result',observation:value.result});
    }}>{value.observation_mode==='result'?'Cancel':'Replace with Result'}</ActionButton>}
    {!row?.confirmation_issue &&
      <ActionButton size="compact" icon="check" variant="primary" disabled={disabled || !decision || !observation.trim() || incomplete}
      onClick={()=>{if(decision) review(decision);}}>
      {reason?'Confirm N/A':decision?'Confirm retest · '+labels[decision]:'Confirm observation'}
    </ActionButton>}
  </div>;
}

function Applicability({entry,edits,value,disabled}:Pick<Props,'entry'|'edits'|'value'> & {disabled:boolean}) {
  const [reason,setReason]=useState(entry?.retry?.exclusion_reason ?? '');
  const saved=entry?.saved;
  if (saved?.excluded_from_execution) return <div className="c6-review">
    <strong>Reason for N/A</strong>
    <p>{saved.exclusion_reason || saved.observation}</p>
    <ActionButton icon="undo" size="compact" disabled={disabled || !!entry?.status}
      onClick={()=>edits.changeApplicability(value,'restore')}>Restore applicability</ActionButton>
  </div>;
  return <div className="c6-review">
    <label className="c6-observation">Reason for N/A
      <textarea rows={2} maxLength={2000} disabled={disabled || !!entry?.retry?.applicability}
        value={reason} onChange={event=>setReason(event.target.value)}/>
    </label>
    <ActionButton icon="check" size="compact" disabled={disabled || !!entry?.status || !reason.trim()}
      onClick={()=>edits.changeApplicability(value,'exclude',reason)}>Confirm N/A</ActionButton>
  </div>;
}

export function WorksheetStepDetails(props:Props) {
  const {step,link,entry,value,edits,measurement,close,sources,openData,openMeasurement,openEvidence,editable}=props;
  const {clear,row,disabled,savingExecution,status,selectSource,review,executionNotice}=useTestedStep(rowKey(value));
  const [sourceOpen,showSource]=useState(!!props.showSources);
  const panel=useRef<HTMLDivElement>(null);
  const signed=props.signed && !!row && !entry?.status && !status.roundPending && !status.reviewCurrent;
  const failed=entry && (props.stale || entry.status==='conflict' || entry.status==='failed' || entry.status==='rejected');
  const decision=signed?entry?.saved?.decision:undefined;
  const heading='Step '+stepNumber(step)+' · '+step.test;
  const current=decision?.outcome ?? (signed?measurement?.outcome:undefined);
  const approver=decision ?? (signed?measurement:undefined);
  const tested=row?.state==='tested';
  const na=decision?.outcome==='not_applicable' || row?.restriction==='not_applicable' ||
    !!entry?.saved?.excluded_from_execution;
  const {fact,reading}=status;
  const missing=entry?.status ? undefined : fact?.missing_records;
  const hasSources=!!(sources || openEvidence) && !!(measurement || signed || fact?.linked ||
    fact?.retest_review || fact?.retest_id || fact?.evidence_review_required || fact?.word_state==='conflict' ||
    reading?.source_token || reading?.options?.length || props.showSources && step.metrics?.length && !missing?.length);
  const reasons=Array.from(new Set([row?.blocked,fact?.result_conflict,...fact?.reasons ?? []])).filter(Boolean);
  const mismatch=!!(reading?.source_token && reading.max_rise && value.result && !readingMatches(value.result,reading));
  const sourcePanel=useRef<HTMLDivElement>(null);
  const focusSources=sourceOpen && (hasSources || !!missing?.length);
  useLayoutEffect(()=>{
    if (focusSources && sourcePanel.current) {
      sourcePanel.current.focus({preventScroll:true});
      sourcePanel.current.scrollIntoView?.({block:'nearest'});
    }
  },[focusSources]);
  useLayoutEffect(()=>{
    const node=panel.current;
    if (!node || props.showSources && document.activeElement===sourcePanel.current) return;
    node.focus({preventScroll:true});
    node.scrollIntoView?.({block:'nearest',inline:'nearest'});
  },[]);
  return <div className="c6-step-details" tabIndex={-1} ref={panel} role="region" aria-label={heading}
    onKeyDown={event=>{
      if(event.key==='Escape' && !event.nativeEvent.isComposing && event.keyCode!==229 && event.target===event.currentTarget) close();
    }}>
    <div className="c6-direct-actions">
      <strong>{heading}</strong>
      <IconButton icon="close" variant="quiet" label="Close details" onClick={close}/>
    </div>
    {props.planActions}
    {reasons.map(reason=><div key={reason} className="c6-warning">{reason}</div>)}
    {fact?.previous_fail && <div>Previous failure · Check the original result and retest round.</div>}
    {fact?.reported_fail && <div>Reported failure · {fact.saved_result}</div>}
    {mismatch && <div className="c6-warning">Report · {value.result} / Original · {reading?.max_rise} °C
      {' · '}{reading?.source} {reading?.locator}. Check the reading before review.</div>}
    <HistoricalDecision record={entry?.saved?.historical_decision}/>
    {current && <strong>Confirmed · {labels[current]}{approver && ' · '+approver.confirmed_by+' · '+new Date(approver.confirmed_at).toLocaleString()}</strong>}
    {!na && (clear ?
      <ActionButton size="compact" icon="undo" disabled={disabled || !!failed} onClick={clear}>Clear conflicting Done</ActionButton>
      : <div>{executionNotice ?? ((row?.effective_tested ?? tested)?'Done':'Not marked Done')}</div>)}
    {status.roundPending && <strong>{pendingRetestLabel}</strong>}
    {failed && <ResolveEntry entry={entry} edits={edits} value={value} base={props.base} stale={props.stale}/>}
    {props.applicability && !status.roundPending && !entry?.latest &&
      (props.showReason || isExclusionMarker(value.comment) || entry?.saved?.excluded_from_execution || entry?.retry?.applicability) &&
      <Applicability key={String(!!entry?.saved?.excluded_from_execution)}
      value={value} entry={entry} edits={edits} disabled={!editable || disabled || !!failed}/>}
    {!na && (entry?.saved?.temperature_conflict || entry?.saved?.customer_exemption) &&
      <label className="c6-observation">Customer exemption
        <textarea rows={2} maxLength={500} disabled={!editable || savingExecution || !!failed || !!entry?.retry?.applicability}
          value={value.customer_exemption ?? ''}
          onChange={event=>edits.change({...value,customer_exemption:event.target.value})}
          onCompositionStart={()=>edits.compose(rowKey(value),true)}
          onCompositionEnd={()=>edits.compose(rowKey(value),false)}
          onBlur={()=>{edits.compose(rowKey(value),false);edits.flush(rowKey(value));}}/>
      </label>}
    {status.reading && <TemperatureSources check={status.reading} disabled={!editable || !!failed || signed || disabled}
      choose={selectSource}/>}
    {measurement && <p>Source · {measurement.source_name}{measurement.summary && ' · '+measurement.summary}</p>}
    {value.observation && value.observation!==value.result && <p>Observation · {value.observation}</p>}
    <div className="c6-criteria">
      <strong>Requirement</strong> {step.requirement || 'Not specified'}
      {step.phase && <> · <strong>Phase</strong> {step.phase}</>}
      {step.samples && <> · <strong>Samples</strong> {step.samples}</>}
      {step.condition && <> · <strong>Condition</strong> {step.condition}</>}
      {step.sample_note && <> · <strong>Sample note</strong> {step.sample_note}</>}
      {step.method && <> · <strong>Method</strong> {step.method}</>}
      {step.condition_review && <div>{step.condition_review}</div>}
    </div>
    {editable && !failed && !signed && !measurement && !status.roundPending &&
      status.reading?.source_token && review && readingMatches(value.result,status.reading) &&
      <div className="c6-direct-actions">
        <span>{status.reading.after_retest?'Retest':'Temperature rise'} · {status.reading.max_rise} °C{status.reading.source && ' · '+status.reading.source}
          {status.reading.locator && ' · '+status.reading.locator}</span>
        {value.comment==='Pass' ? <ActionButton icon="check" size="compact" variant="primary"
          disabled={disabled || !!entry?.needsRefresh || !!entry?.uncertainWrite || !!row?.confirmation_issue}
          onClick={()=>review('pass')}>{status.reading.after_retest?'Confirm retest · Pass':'Review measurement · Pass'}</ActionButton> :
          <span>Review the reading and Comment before confirming.</span>}
      </div>}
    {editable && !failed && !signed && !measurement && step.qualitative && !step.metrics?.length &&
      edits.data.retest_reviews?.some(item=>rowKey(item)===rowKey(value)) &&
      <RetestObservation key={JSON.stringify([value.result,value.comment])} value={value} step={step} entry={entry} edits={edits}/>}
    <div ref={sourcePanel} tabIndex={-1} onKeyDown={event=>{
      if (event.key==='Escape' && event.currentTarget===event.target) close();
    }}>
    {!!missing?.length && <div className="c6-missing">Original test data missing · {missing.map(item=>item.label).join(', ')}.
      {' '}Link the original readings for this step. The saved result stays in the working copy.</div>}
    <div className="c6-direct-actions">
      {hasSources && <ActionButton size="compact" icon="list" aria-expanded={sourceOpen}
        onClick={()=>sources?showSource(!sourceOpen):openEvidence?.()}>{sources && sourceOpen?'Hide result sources':'View result sources'}</ActionButton>}
      {props.onReviewBasis && <ActionButton size="compact" icon="arrow-right" onClick={props.onReviewBasis}>Go to Chapter 5</ActionButton>}
      {openMeasurement && <ActionButton size="compact" icon="tray-import" onClick={openMeasurement}>Import measurement data</ActionButton>}
      {openData && <ActionButton size="compact" icon="folder" onClick={()=>openData(link)}>Import data or reference a report</ActionButton>}
    </div>
    {sourceOpen && hasSources && sources?.(link)}
    </div>
    {props.manualReview}
  </div>;
}
