import {memo,useLayoutEffect,type ReactNode} from 'react';
import type {WorksheetRow as Step} from '../../api/resultsWorksheet';
import {TestedCell,useTestedStep} from './TestedProgress';
import {context,type WorksheetContext} from './WorksheetCells';
import {CellInput} from './WorksheetInput';
import {canWithdraw,quickHints} from './worksheetQuick';
import {decisionFor,resultOptions,reviewReading} from './worksheetCurrent';
import {isExclusionMarker} from './worksheetReplies';
import './worksheetDirect.css';

type Props=WorksheetContext & {
  headers:string[];index:number; selected:boolean;select:(row:{step:Step})=>void;
  signed?:boolean;suggest:boolean;full:boolean;showSamples:boolean;
  detail?:ReactNode; toggle:(index:number,showReason?:boolean)=>void; applicability?:boolean;
};

function rowMessage(props:Props,state:ReturnType<typeof context>,stepState:ReturnType<typeof useTestedStep>) {
  const {match:{step,differences,unmatched},entry,readback,measurements}=props;
  const {value,stale}=state;
  const {row,issue,status}=stepState;
  const comment=value.comment.trim().toLowerCase().replace(/[.。]+$/,'');
  if (unmatched) return 'Check which result belongs to this step.';
  if (entry?.status==='conflict') return entry.latest?'This step also changed in another window.':entry.message;
  if (entry?.status==='failed' || entry?.status==='rejected') return entry.message || 'Input not saved. Retry this step.';
  if (stale || entry?.needsRefresh) return 'Compare the two edits before saving this step.';
  if (status.roundPending) return 'Retest required';
  if (entry?.saved?.retest_review) return 'Review after retest';
  if (row?.restriction==='not_applicable' || stepState.currentExecution && entry?.saved?.excluded_from_execution) return '';
  if (stepState.currentExecution) {
    if (entry?.saved?.temperature_conflict && !entry.status)
      return 'Pass conflicts with the temperature limit. Correct the result or enter a customer exemption in Details.';
    if (isExclusionMarker(value.comment)) return 'Add a reason to confirm N/A.';
    return row?.blocked || measurements?.status==='review' && 'Review measurement data.' || '';
  }
  if (step.execution_issue || row?.blocked) return step.execution_issue || row?.blocked;
  // Keep the exact report and Matrix values visible through a group skip.
  if (entry?.saved?.body_basis_review && entry.saved.word_reason && !entry.status) return entry.saved.word_reason;
  if (issue) {
    if (!issue.startsWith('Decision pending.')) return issue;
    // An empty Comment can be the consequence of an unsafe reading. Keep
    // that actionable reason when a group request skips the row.
    const reason=status.temperature && !comment && reviewReading(value,status.reading);
    return reason || (row?.state==='tested'?'Tested · Decision pending':issue);
  }
  if (entry?.quickWarning || entry?.saved?.quick_issue) return entry.quickWarning || entry.saved?.quick_issue;
  if (row?.confirmation_issue) return row.confirmation_issue;
  if (entry?.saved?.body_basis_review || readback?.body_basis_review || differences.includes(2))
    return entry?.saved?.word_reason || 'Check test conditions and requirements.';
  if (entry?.saved?.word_state==='conflict') return entry.saved.word_reason || 'Check which result to keep.';
  if (measurements?.status==='review') return 'Review measurement data.';
  if (status.confirmed) return '';
  if (entry?.status==='pending' || entry?.status==='saving') return '';
  if (comment==='pending' || comment==='pending*') return '';
  if (isExclusionMarker(value.comment)) return 'Add a reason to confirm N/A.';
  if (decisionFor(comment)==='fail' || readback?.reported_fail) return 'Fail · Check observation';
  if (entry?.saved?.revocation) return 'Confirmation withdrawn';
  if (status.temperature) return reviewReading(value,status.reading) ||
    (status.reading?.after_retest?'Review after retest':'');
  if (comment==='pass' && value.result && !props.signed && step.qualitative && !state.candidate) {
    const normalize=(s:string)=>s.trim().toLowerCase().replace(/[.。]+$/,'').trim();
    const known=[step.normal_result,...(step.normal_alternatives??[])].some(item=>item && normalize(item)===normalize(value.result));
    if (!known || value.observation_mode==='separate') return 'Check this observation before confirming Pass.';
  }
  if (comment && !decisionFor(comment) && !props.signed) return 'Decision pending';
  return '';
}

function TestDescription({step,test,description,showSamples,full}:{step:Step;test:string;description:string;showSamples:boolean;full:boolean}) {
  const same=(s:string)=>!s.trim() || s.trim()===test.trim();
  const parts=[step.phase,step.method,step.condition,step.sample_note,
    showSamples && step.samples?'Samples · '+step.samples:undefined];
  const context=[...new Set(parts.filter((s):s is string=>!!s && !same(s) && s.trim()!==description.trim()))];
  return <>
    <strong>{test}</strong>
    {!full && !same(description) && <span className="c6-step-description">
      <span className="c6-assist">Step Description · </span>{description}
    </span>}
    {context.map(text=><span className="c6-step-condition" key={text}>{text}</span>)}
  </>;
}

export const WorksheetDirectRow=memo(function WorksheetDirectRow(props:Props) {
  const state=context(props);
  const {key,allowed,value,locked,candidate,stale,review}=state;
  const tested=useTestedStep(key);
  const {status,row}=tested;
  const {match,edits,entry,measurements,selected,headers,showSamples,full,signed,detail}=props;
  const {step,values,unmatched}=match;
  const issue=rowMessage(props,state,tested);
  const error=entry?.status==='conflict' || entry?.status==='failed' || entry?.status==='rejected';
  const token=edits?.data.review_token;
  const changed=!!entry?.status || stale || !!entry?.needsRefresh;
  const protectedRow=stale || unmatched || match.differences.includes(2) || match.differences.includes(3) ||
    !!candidate || !!measurements || !!props.readback && !status.temperature ||
    review && !(status.temperature && props.blocked && !entry?.saved?.body_basis_review);
  const na=row?.restriction==='not_applicable' || !!(tested.currentExecution && entry?.saved?.excluded_from_execution);
  const excluded=!!(tested.currentExecution && entry?.saved?.excluded_from_execution &&
    (entry.saved.current_execution || props.applicability) && !entry.saved.decision && !unmatched);
  const hints=protectedRow || na?{}:quickHints(status,step,entry,value,props.suggest,token);
  const withdraw=!protectedRow && canWithdraw(entry,status,token);
  const decision=entry?.saved?.decision;
  // A valid historical decision can lack a separate execution event. Keep
  // the signed text intact and leave Tested empty until actually recorded.
  const effective=!changed && (status.confirmed || na || tested.currentExecution && !!row?.effective_tested);
  const failed=decisionFor(value.comment)==='fail' || props.readback?.reported_fail || (signed && decision?.outcome==='fail');
  const pending=/^pending\*?[.。]*$/i.test(value.comment.trim());
  const outcome=effective && (measurements?.outcome ?? decision?.outcome);
  const toggle=()=>props.toggle(props.index);
  useLayoutEffect(()=>{
    if (edits && signed && decision && entry?.saved && !changed && !review && !measurements) {
      edits.rememberConfirmation(entry.saved,step.requirement,step.condition);
    }
  },[signed,decision,entry,changed,review,measurements,edits,step]);
  const label='Details for step '+step.token;
  const hintId='result-help-'+props.index;
  return <>
    <tr data-step-row="" data-step-index={props.index} data-attention={!!issue || undefined}
      data-outcome={na?undefined:failed?'Fail':outcome==='pass'?'Pass':undefined}
      data-unconfirmed={!effective} data-suggested={!!(hints.result || hints.comment || candidate)}
      className={selected?'is-target':undefined} onFocus={()=>props.select(match)}>
      {values.map((text,i)=>{
        if(!full && i===3) return null;
        const field=i===4?'result':i===5?'comment':undefined;
        return <td key={i} data-label={headers[i]} data-result={i===4?'':undefined} data-column={field}
          className={field && allowed?'c6-entry':undefined} tabIndex={i===4?-1:undefined}
          aria-label={i===4?'Step '+step.token+' Result':undefined}
          onClick={event=>{if(event.target===event.currentTarget) props.select(match);}}>
          {field && edits && (allowed || excluded) ? <CellInput field={field} value={value} edits={edits} excluded={excluded}
            locked={excluded || !!locked || tested.savingExecution || !!entry?.retry?.applicability || !!(props.applicability && na)}
            onExclude={props.applicability?()=>props.toggle(props.index,true):undefined}
            direct help={issue?hintId:undefined} quick={false} withdraw={withdraw} wordings={field==='result'?resultOptions(step):undefined}
            reading={status.reading} hint={candidate?.[field] ?? hints[field]}/> :
            i===1 ? <TestDescription step={step} test={text} description={values[3]} showSamples={showSamples} full={full}/> :
            field && entry && !unmatched && !measurements?.adopted ? value[field] : text}
          {i===0 && edits && <button type="button" className="c6-step-open" aria-label={label}
            aria-expanded={!!detail} onClick={toggle}>Details</button>}
          {i===4 && issue && <div className="c6-difference c6-direct-problem" role={error?'alert':undefined}
            data-error={error} id={hintId}>
            <span>{issue}</span>{!detail && <button type="button" className="c6-step-open"
              aria-label={(error?'Resolve':'Review')+' step '+step.token} onClick={toggle}>
              {error?'Resolve':'Review step'}</button>}
          </div>}
          {i===5 && !tested.currentExecution && failed && !effective && !issue?.startsWith('Fail') && <span className="c6-verdict">Fail · Unconfirmed</span>}
          {i===5 && pending && !issue && !na && <span className="c6-note">
            {tested.executionNotice ?? (row?.state==='tested'?'Tested · Decision pending':row?.state==='not_tested'?'Not tested':'Execution not recorded')}
          </span>}
          {i===5 && na && !excluded && <span className="c6-note">Not applicable</span>}
        </td>;
      })}
      <td className="c6-sign" data-label="Tested">
        <div><TestedCell identity={key} token={step.token} decisionPending={pending}
          excluded={tested.currentExecution && na} changingApplicability={!!entry?.retry?.applicability}
          openReview={status.reading?.after_retest && !status.confirmed?
            ()=>{if (!detail) toggle();}:undefined}/></div>
      </td>
    </tr>
    {detail && <tr className="c6-detail-row"><td colSpan={full?7:6}>{detail}</td></tr>}
  </>;
});
