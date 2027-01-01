import {stepNumber} from './reportStepPlan';
import {memo,useLayoutEffect,useState,type ReactNode} from 'react';
import type {WorksheetRow as Step} from '../../api/resultsWorksheet';
import {TestedCell,useTestedStep} from './TestedProgress';
import {context,type WorksheetContext} from './WorksheetCells';
import {CellInput} from './WorksheetInput';
import {useInternalReport} from './reportContentMode';
import {quickHints} from './worksheetQuick';
import {decisionFor,resultOptions} from './worksheetCurrent';
import {resultTemplates} from './worksheetResultTemplates';
import {isExclusionMarker} from './worksheetReplies';
import {StepControls,useStepMenu,type StepActions} from './WorksheetStepActions';
import './worksheetDirect.css';

type Props=WorksheetContext & {
  openStep?:StepActions;openMeasurement?:()=>void;
  headers:string[];index:number; selected:boolean;select:(row:{step:Step})=>void;
  signed?:boolean;suggest:boolean;
  detail?:ReactNode; toggle:(index:number,showReason?:boolean)=>void; applicability?:boolean;
};

function rowMessage(props:Props,state:ReturnType<typeof context>,stepState:ReturnType<typeof useTestedStep>,conflict?:string) {
  const {match:{step,differences,unmatched},entry,readback}=props;
  const {value,stale}=state;
  const {row,status}=stepState;
  if (unmatched) return 'Unmatched · Check which result belongs to this step.';
  if (entry?.status==='conflict') return entry.latest?'This step also changed in another window.':entry.message;
  if (entry?.status==='failed' || entry?.status==='rejected') return entry.message || 'Input not saved. Retry this step.';
  if (stale || entry?.needsRefresh) return 'Compare the two edits before saving this step.';
  if (status.roundPending) return 'Retest required';
  if (!status.confirmed && (entry?.saved?.retest_review || status.reading?.after_retest)) return 'Review after retest';
  if (row?.confirmation_issue) return row.confirmation_issue;
  if (row?.restriction==='not_applicable' || entry?.saved?.excluded_from_execution) return '';
  if (isExclusionMarker(value.comment)) return 'Add a reason to confirm N/A.';
  if (entry?.saved?.body_basis_review || readback?.body_basis_review || differences.includes(2))
    return entry?.saved?.word_reason || 'Check test conditions and requirements.';
  if (entry?.saved?.word_state==='conflict') return entry.saved.word_reason || 'Check which result to keep.';
  return conflict || step.execution_issue || row?.blocked || '';
}

export const WorksheetDirectRow=memo(function WorksheetDirectRow(props:Props) {
  const internal=useInternalReport();
  const state=context(props);
  const {key,allowed,value,locked,candidate,stale,review}=state;
  const tested=useTestedStep(key);
  const {status,row}=tested;
  const {match,edits,entry,measurements,selected,headers,signed,detail}=props;
  const {step,values,unmatched}=match;
  const [missedChoice,setMissedChoice]=useState(false);
  const error=entry?.status==='conflict' || entry?.status==='failed' || entry?.status==='rejected';
  const changed=!!entry?.status || stale || !!entry?.needsRefresh;
  const protectedRow=stale || unmatched || match.differences.includes(2) || match.differences.includes(3) ||
    !!candidate || !!measurements || !!props.readback && !status.temperature ||
    review && !(status.temperature && props.blocked && !entry?.saved?.body_basis_review);
  const na=row?.restriction==='not_applicable' || !!(entry?.saved?.excluded_from_execution);
  const excluded=!!(entry?.saved?.excluded_from_execution &&
    (entry.saved.current_execution || props.applicability) && !entry.saved.decision && !unmatched);
  const hints=protectedRow || na?{}:quickHints(status,step,entry,value,props.suggest);
  // The API also returns a limit-only check when no measurement exists.
  const reading=status.reading;
  const hasSource=reading && (reading.source_token || reading.source || reading.max_rise ||
    reading.options?.length || reading.after_retest);
  const templates=!protectedRow && !na && !signed && !status.roundPending &&
    !props.blocked && !props.readback && !hasSource && !value.base_result && !value.base_comment &&
    !entry?.saved?.decision && !entry?.saved?.measurement_id && !entry?.saved?.body_written &&
    !entry?.saved?.retest_review && !entry?.saved?.temperature_basis && !step.execution_issue ?
    resultTemplates(step.result_templates):undefined;
  function hint(field:'result'|'comment') {
    if (na || value[field] || entry?.saved?.body_fields?.[field]==='clear' ||
        field==='comment' && entry?.commentEdited) return;
    return candidate?.[field] || hints[field] || (field==='result'?'Enter result':'Pending');
  }
  const decision=entry?.saved?.decision;
  const effective=na || (row?.effective_tested ?? row?.state==='tested');
  useLayoutEffect(()=>{if (effective) setMissedChoice(false);},[effective]);
  const manualDone=!effective && !tested.markDone;
  const conflict=changed || na ? undefined : entry?.saved?.temperature_conflict ?
    (/^acceptable[.。]*$/i.test(value.comment.trim())?'Acceptable':'Pass')+
      ' conflicts with the temperature limit. Correct the result or enter a customer exemption in Details.' :
    status.resultConflict;
  const issue=rowMessage(props,state,tested,conflict) || (missedChoice && !effective ?
    'Done was unavailable. Check Done when progress is available.' : '');
  const failed=decisionFor(value.comment)==='fail' || props.readback?.reported_fail || (signed && decision?.outcome==='fail');
  const outcome=effective && !status.reviewCurrent && (measurements?.outcome ?? decision?.outcome);
  const toggle=()=>props.toggle(props.index);
  const popup=useStepMenu();
  const number=stepNumber(step);
  const label='Details for step '+number;
  const reviewData=measurements?.status==='review';
  const hintId='result-help-'+props.index;
  return <>
    <tr data-step-row="" data-step-index={props.index} data-attention={!!issue || reviewData || undefined}
      data-conflict={!!conflict && conflict===issue || undefined}
      data-outcome={na?undefined:failed?'Fail':outcome==='pass'?'Pass':undefined}
      data-unconfirmed={!effective} data-suggested={!!(hints.result || hints.comment || candidate || templates?.length)}
      className={selected?'is-target':undefined} onFocus={()=>props.select(match)} onContextMenu={popup.contextMenu}>
      {values.map((text,i)=>{
        const field=i===4?'result':i===5?'comment':undefined;
        return <td key={i} data-label={headers[i]} data-result={i===4?'':undefined} data-column={field}
          className={field && allowed?'c6-entry':undefined} tabIndex={i===4?-1:undefined}
          aria-label={i===4?'Step '+number+' Result':undefined}
          onClick={event=>{if(event.target===event.currentTarget) props.select(match);}}>
          {field && edits && (allowed || excluded) ? <CellInput field={field} value={value} edits={edits} displayNumber={number} excluded={excluded}
            locked={excluded || !!locked || tested.savingExecution || !!entry?.retry?.applicability || !!(props.applicability && na)}
            onExclude={props.applicability?()=>props.toggle(props.index,true):undefined}
            help={issue?hintId:undefined}
            wordings={field==='result'?resultOptions(step):undefined}
            templates={field==='result'?templates:undefined}
            cleared={entry?.saved?.body_fields?.result==='clear'}
            onChoice={manualDone?()=>setMissedChoice(true):tested.markDone}
            normalResult={hints.comment==='Pass'?hints.result:undefined}
            reading={status.reading} hint={hint(field)}/> :
            i===0 ? <span className="rs-step">
              {props.openStep?<StepControls popup={popup} token={number} busy={tested.savingExecution} open={props.openStep}/>:step.display_number ?? text}
            </span> :
            i===1 ? <strong>{text}</strong> :
            field && entry && !unmatched && !measurements?.adopted ? value[field] : text}
          {!internal && match.differences.includes(i) && <div className="c6-difference">
            <span>Matrix</span> <span>{match.baseline[i]}</span>
          </div>}
          {i===4 && measurements && !reviewData && <span className="c6-note">
            Measured · {measurements.outcome==='pass'?'Pass':measurements.outcome==='fail'?'Fail':'Pending'}
          </span>}
          {i===4 && reviewData && <div className="c6-difference c6-direct-problem">
            {props.openMeasurement ? <button type="button" className="c6-step-open"
              aria-label={'Review data · '+number} onClick={props.openMeasurement}>Review data</button> :
              <span>Review data</span>}
          </div>}
          {i===0 && edits && <button type="button" className="c6-step-open" aria-label={label}
            aria-expanded={!!detail} onClick={toggle}>Details</button>}
          {i===4 && issue && <div className="c6-difference c6-direct-problem" role={error?'alert':undefined}
            data-error={error} id={hintId}>
            <span>{issue}</span>{!detail && <button type="button" className="c6-step-open"
              aria-label={(error?'Resolve':'Review')+' step '+number} onClick={toggle}>
              {error?'Resolve':'Review step'}</button>}
          </div>}
          {i===5 && na && !excluded && <span className="c6-note">Not applicable</span>}
        </td>;
      })}
      <td className="c6-sign" data-label="Done">
        <div><TestedCell identity={key} token={number}
          excluded={na} changingApplicability={!!entry?.retry?.applicability}/></div>
      </td>
    </tr>
    {detail && <tr className="c6-detail-row"><td colSpan={7}>{detail}</td></tr>}
  </>;
});
