import {useEffect,useLayoutEffect,useRef,useState} from 'react';
import {ActionBar,ActionButton} from '../../components/common/Actions';
import {changeReportStepPlan,getReportStepPlan,type PlanCommand,type ReportEdition,type ReportStepPlan,type StepChange} from '../../api/reportStepPlan';
import {getReportAuthoring} from '../../api/reportAuthoring';
import type {WorksheetIdentity} from '../../api/resultsWorksheet';
import {MatrixConditionDecision,readConditionChange,type ConditionAction,type ConditionChange} from '../matrix-editor/MatrixConditionDecision';
import {PlanFields,PlanImpact,PlanRange,type PlanScope} from './PlanStepFields';
import {checkPlan,copiedFields,editionOf,emptyFields,groupName,insertCommand,locatePlanStep,methodFields,relatedSteps,stepFields,stepNumber,
  type ApplyPlan,type PlanOrigin,type PlanSelection} from './reportStepPlan';
import {StepPanel} from './StepPanel';

type Props={
  project:string;matrix:string;origin:PlanOrigin;anchor:HTMLElement;blocked?:string;
  report?:ReportEdition;begin?:()=>Promise<()=>void>;close:()=>void;applied:ApplyPlan;go?:(step:WorksheetIdentity)=>void;
};
const actions={insert:'Insert group step',edit:'Edit test step',move:'Move group step',remove:'Delete group step'};
const message=(cause:unknown)=>cause instanceof Error?cause.message:'Could not verify the Matrix plan. Try again.';

function OpenMatrix({project}:{project:string}) {
  return <a href={'/projects/'+encodeURIComponent(project)+'/matrix-editor'} target="_blank" rel="noopener noreferrer">
    Open Matrix Editor</a>;
}

export function ReportPlanEditor(props:Props) {
  const {project,matrix,origin,anchor,close}=props;
  const [attempt,retry]=useState(0);
  const [issue,report]=useState('');
  const [loaded,set]=useState<{plan:ReportStepPlan;selection:PlanSelection}>();
  const [busy,wait]=useState(false);
  const source=useRef(origin).current;
  useEffect(()=>{
    const stop=new AbortController();
    report('');
    void getReportStepPlan(project,stop.signal).then(plan=>{
      if (stop.signal.aborted) return;
      if (plan.blocked) throw new Error(plan.blocked);
      checkPlan(plan,matrix,source,props.report);
      set({plan,selection:locatePlanStep(plan,source)});
    }).catch(cause=>{if (!stop.signal.aborted) report(message(cause));});
    return ()=>stop.abort();
  },[project,matrix,source,attempt]);
  const title=source.kind==='method'?'Edit shared method':source.kind==='sequence'?'Test sequence · '+source.test:
    source.copy?'Duplicate group step':actions[source.action];
  return <StepPanel {...{anchor,title,busy,close}}>
    {loaded?<PlanForm {...props} {...loaded} origin={source} busy={busy} wait={wait}/>:
      <>
        {issue?<div role="alert" className="rs-error">{issue} <OpenMatrix project={project}/></div>:
          <div role="status">Reading the current Matrix…</div>}
        <ActionBar label="Plan actions">
          {issue && <ActionButton size="compact" icon="refresh" onClick={()=>retry(n=>n+1)}>Check again</ActionButton>}
          <ActionButton size="compact" variant="quiet" onClick={close}>Cancel</ActionButton>
        </ActionBar>
      </>}
  </StepPanel>;
}

type FormProps=Props & {plan:ReportStepPlan;selection:PlanSelection;busy:boolean;wait:(value:boolean)=>void};
function PlanForm(props:FormProps) {
  const {plan,selection,origin,close,go,busy,blocked}=props;
  const {group,matches,source,unscoped}=selection;
  const [step,select]=useState(selection.step);
  const [action,choose]=useState(selection.action);
  const [undecided,requireChoice]=useState(!!selection.hint);
  const [position,move]=useState(selection.position ?? (step?.sequence ?? group.steps.length)+(action==='insert'?1:0));
  const copy=source && origin.kind==='step' && origin.copy?
    copiedFields(source.generated_note?{...source,description:''}:source):undefined;
  const [fields,change]=useState(()=>action==='insert'?(source?copy?.fields ?? methodFields(source):
    {...emptyFields,test:origin.kind==='sequence'?origin.test:''}):{...stepFields(step!),
      ...(origin.kind==='method'?origin.typed:undefined)});
  const related=selection.related ?? (step?relatedSteps(plan.groups,step):[]);
  const oneStep=origin.kind!=='method';
  const [range,setRange]=useState<PlanScope>(()=>oneStep?{scope:'step',ids:step?[step.step_id]:[]}:
    unscoped?{scope:'pick',ids:[]}:{scope:'group',ids:related.filter(item=>item.group.id===group.id).map(item=>item.step.step_id)});
  const [issue,report]=useState('');
  const [check,review]=useState<ConditionChange|null>(null);
  const [receipt,remember]=useState<ReportStepPlan>();
  const latest=useRef(props);
  latest.current=props;
  const active=useRef(true);
  const panel=useRef<HTMLFieldSetElement>(null);
  useLayoutEffect(()=>{
    active.current=true;
    if (selection.action!=='remove') panel.current?.querySelector<HTMLElement>('input[type=text], select, button')?.focus();
    return ()=>{active.current=false;};
  },[]);
  const insert=action==='insert';
  const edit=action==='edit';
  const scopedText=origin.kind==='method' && fields.requirement!==step?.requirement &&
    /^\s*Group .+? · Step .+? —/m.test(fields.requirement);
  const command:StepChange=insert?insertCommand(group,position,fields):
    edit?{action,step_ids:range.ids,...stepFields(fields,step!)}:
    {action,step_ids:step?[step.step_id]:[],...(action==='move' && {position})};
  const valid=insert?fields.test.trim():step && (edit?fields.test.trim() && range.ids.length &&
    Object.keys(stepFields(fields,step)).length:action==='move'?position!==step.sequence:group.steps.length>1);
  function changeRange(next:PlanScope) {
    if (!oneStep && step && next.ids.length && !next.ids.includes(step.step_id)) {
      const nextStep=related.find(item=>item.step.step_id===next.ids[0])?.step;
      if (nextStep) {
        change({...stepFields(nextStep),...stepFields(fields,step)});
        select(nextStep);
      }
    }
    setRange(next);
  }
  function reset(next:StepChange['action'],item=step) {
    report('');
    requireChoice(false);
    choose(next);
    select(item);
    if (!item) return;
    move(next==='insert'?item.sequence+1:item.sequence);
    change(next==='insert'?methodFields(item):stepFields(item));
    setRange({scope:'step',ids:[item.step_id]});
  }
  async function apply(decision?:ConditionAction) {
    if (busy || !valid || blocked || undecided || scopedText) return;
    const request:PlanCommand={...command,matrix_id:plan.matrix_id,revision:plan.revision,...editionOf(plan),
      ...(decision && check && {condition_action:decision,condition_token:check.change_token})};
    props.wait(true);
    report('');
    review(null);
    let release:(()=>void)|undefined;
    try {
      release=await props.begin?.();
      if (!active.current) return;
      checkPlan(plan,latest.current.matrix,origin,latest.current.report);
      const next=receipt ?? await changeReportStepPlan(props.project,request);
      if (!active.current) return;
      remember(next);
      if (next.matrix_id!==plan.matrix_id || (editionOf(plan) && !editionOf(next)))
        throw new Error('The saved Matrix or report identity changed. Reopen the report to verify it.');
      // Moving linked evidence may advance the report in this very transaction.
      // Read the new authoring state before asking for its outline. A failed
      // read may be retried, but must never repeat the accepted Matrix command.
      const report=props.report && await getReportAuthoring(props.project);
      if (!active.current) return;
      const expected=editionOf(next) ?? props.report;
      if (expected && (!report || report.project_id!==props.project || report.context.matrix_id!==next.matrix_id ||
          report.revision!==expected.report_revision || report.outputs.at(-1)?.output_id!==expected.report_output_id ||
          !report.live?.internal))
        throw new Error('The report changed during the update. Reopen the current report to check linked data.');
      checkPlan(plan,latest.current.matrix,origin,latest.current.report);
      if (latest.current.blocked) throw new Error(latest.current.blocked);
      latest.current.applied(next,report);
    } catch(cause) {
      if (!active.current) return;
      const conflict=readConditionChange(cause);
      if (conflict) review(conflict);
      else report(message(cause));
    } finally {
      release?.();
      if (active.current) props.wait(false);
    }
  }
  const positions=group.steps.filter(s=>insert || s.step_id!==step?.step_id);
  return <>
    <fieldset className="rs-form" disabled={busy || !!receipt} ref={panel}>
      {origin.kind==='sequence' && <>
        {undecided && <div role="alert" className="rs-error">{selection.hint}</div>}
        <div className="rs-line">
          <strong>{groupName(group)}</strong>
          {(!!matches.length || undecided) && <label>Action<select value={undecided?'':action}
            onChange={e=>reset(e.target.value as StepChange['action'])}>
            {undecided && <option value="" disabled>Choose a change</option>}
            {Object.entries(actions).map(([key,text])=>(matches.length || key==='insert') &&
              <option value={key} key={key}>{text}</option>)}</select></label>}
          {step && (matches.length>1?<label>Occurrence<select value={step.step_id}
            onChange={event=>reset(action,matches.find(item=>item.step_id===event.target.value))}>
            {matches.map(item=><option key={item.step_id} value={item.step_id}>Step {stepNumber(item)}{item.condition && ' · '+item.condition}</option>)}
          </select></label>:<span>Step {stepNumber(step)}</span>)}
          {go && step && <ActionButton size="compact" variant="quiet" onClick={()=>go({
            group_id:group.id,row_id:step.row_id,step_token:step.token})}>Go to test results</ActionButton>}
        </div>
      </>}
      {origin.kind==='step' && <strong>{groupName(group)} · Step {stepNumber(step!)} · {step!.test}</strong>}
      {origin.kind==='method' && <small>{related.length===1 && step && groupName(group)+' · Step '+stepNumber(step)+' · '}
        Use the Chapter 5 text cells for wording only.</small>}
      {origin.kind==='method' && new Set(related.map(item=>item.step.requirement)).size>1 &&
        <div className="rs-requirements">{related.map(item=><div key={item.step.step_id}>
          <strong>{groupName(item.group)} · Step {stepNumber(item.step)}</strong> {item.step.requirement || 'No requirement'}
        </div>)}</div>}
      {!undecided && origin.kind==='sequence' && insert && step && <div className="rs-line">
        <ActionButton size="compact" onClick={()=>move(step.sequence)}>Insert before Step {stepNumber(step)}</ActionButton>
        <ActionButton size="compact" onClick={()=>move(step.sequence+1)}>Insert after Step {stepNumber(step)}</ActionButton>
      </div>}
      {!undecided && (insert || action==='move') && <label className="rs-position">Position
        <select value={position} onChange={event=>move(Number(event.target.value))}>
          <option value={1}>Before Step {positions.length?stepNumber(positions[0]):'1'}</option>
          {positions.map((item,i)=><option key={item.step_id} value={i+2}>After Step {stepNumber(item)} · {item.test}</option>)}
        </select></label>}
      {!undecided && (insert || edit) && <PlanFields groups={plan.groups} {...{group,insert,fields,change}}/>}
      {scopedText && <div className="rs-error" role="alert">Enter one requirement for the selected steps. Chapter 5 adds the group and step labels automatically.</div>}
      {!!copy?.omitted.length && <small role="status">Review blank fields. The original chart or table citations were left out.</small>}
      {copy && source?.generated_note && <small>Matrix note {source.generated_note} stays with the original step.</small>}
      {edit && step && <PlanRange {...{oneStep,unscoped,related,range}} anchor={{group,step}} change={changeRange}/>}
      {!undecided && <PlanImpact {...{group,step,action,fields,position}} groups={plan.groups} selected={range.ids.length}/>}
      {action==='remove' && group.steps.length===1 && <div role="alert">Keep one step in this group or adjust the group in Matrix.</div>}
      {!receipt && (blocked || issue) && <div role="alert" className="rs-error">{blocked || issue} {issue && <OpenMatrix project={props.project}/>}</div>}
      <ActionBar label="Plan actions">
        <ActionButton variant={action==='remove'?'risk':'primary'} size="compact" busy={busy}
          disabled={!valid || !!blocked || undecided || scopedText} onClick={()=>void apply()}>Apply</ActionButton>
        <ActionButton variant="quiet" size="compact" autoFocus={selection.action==='remove'} onClick={close}>Cancel</ActionButton>
      </ActionBar>
    </fieldset>
    {receipt && !busy && <div className="rs-error" role="alert">
      The Matrix change was saved. {issue || blocked}
      <ActionButton size="compact" icon="refresh" disabled={!!blocked} onClick={()=>void apply()}>Retry refresh</ActionButton>
      <ActionButton size="compact" variant="quiet" onClick={close}>Close</ActionButton>
    </div>}
    {check && <MatrixConditionDecision change={check} disabled={busy} cancel={()=>review(null)} confirm={value=>void apply(value)}/>}
  </>;
}
