import {createContext, useContext, useLayoutEffect, useRef, useState, type ReactNode} from 'react';
import {ActionButton} from '../../components/common/Actions';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {WorksheetGroup} from '../../api/resultsWorksheet';
import type {StepLink} from './stepLink';

type Tool='force'|'llcr'|'electrical'|'results'|'measurements';
// This only prioritizes a reader. The measurement rules still check scope,
// samples, identity and acceptance independently of the display name.
export function temperatureReader(test?:string) {
  return !!test && /\b(?:t|temperature)[\s-]*rise\b/i.test(test);
}
type Session={
  step:StepLink; expanded:boolean; changed:boolean; tool?:Tool;
  metrics:string[]; name:string; different?:boolean;
};

// Pin a step-specific import by the physical Matrix identity. A step index
// in a previously displayed list is not sufficient after a plan change.
const ImportStep=createContext<number|undefined>(undefined);
export const useImportStep=()=>useContext(ImportStep);

function sameStep(a:StepLink,b:StepLink) {
  return a.matrix===b.matrix && a.projectId===b.projectId && a.group===b.group &&
    a.row===b.row && a.token===b.token && a.retest===b.retest;
}

export function useStepTools(onPending?:(pending:boolean)=>void) {
  const [session,setSession]=useState<Session>();
  const trigger=useRef<HTMLElement|null>(null);
  function open(step:StepLink,group?:WorksheetGroup,tool?:Tool) {
    if (document.activeElement instanceof HTMLElement) trigger.current=document.activeElement;
    const row=group?.id===step.group ? group.rows.find(r=>r.row_id===step.row && r.token===step.token) : undefined;
    const label=group?.label ?? step.group;
    const name=(/^group\s/i.test(label)?label:'Group '+label)+' · Step '+step.token+(row?' · '+row.test:'');
    setSession(current=>{
      if (current && !sameStep(current.step,step) && current.changed) return {...current,different:true,expanded:true};
      if (current && sameStep(current.step,step)) return {...current,different:false,expanded:true,tool};
      return {step,expanded:true,changed:false,tool,metrics:row?.metrics ?? [],name};
    });
  }
  function close(discard=false) {
    if (discard) { setSession(undefined); onPending?.(false); }
    else setSession(current=>current && {...current,expanded:false,different:false});
    if (trigger.current?.isConnected) trigger.current.focus({preventScroll:true});
  }
  function changed() {
    onPending?.(true);
    setSession(current=>current && !current.changed?{...current,changed:true}:current);
  }
  return {session,open,close,changed,setSession};
}

type Contents=Record<Tool,ReactNode>;
export function ReportStepTools({state,tools,disabled,contents,addSource}:{
  state:ReportAuthoringState;tools:ReturnType<typeof useStepTools>;disabled:boolean;
  contents:Contents;addSource:()=>void;
}) {
  const {session,changed,close,setSession}=tools;
  const panel=useRef<HTMLElement>(null);
  const target=session?.step;
  const matches=target && state.context.steps.filter(row=>row.group_id===target.group && row.row_id===target.row && row.step_token===target.token);
  const index=target && target.matrix===state.context.matrix_id && target.projectId===state.project_id && matches?.length===1
    ? state.context.steps.indexOf(matches[0]):-1;
  const metrics=session?.metrics ?? [];
  const primary:Tool=metrics.includes('force')?'force':metrics.some(v=>['llcr','cr','ir','dwv'].includes(v))?'electrical':
    temperatureReader(state.context.steps[index]?.test_item)?'measurements':'results';
  useLayoutEffect(()=>{
    if (!session?.expanded) return;
    const root=panel.current;
    const key=session.tool ?? (!session.changed && index>=0 ? primary : undefined);
    const part=key && root?.querySelector<HTMLElement>('[data-tool="'+key+'"]');
    const details=part && (part.matches('details')?part:part.querySelector('details'));
    if (details) {
      details.parentElement?.closest('details')?.setAttribute('open','');
      details.setAttribute('open','');
      details.querySelector('summary')?.focus();
    } else root?.querySelector('strong')?.focus({preventScroll:true});
  },[session?.expanded,session?.tool,session?.step,primary,index]);
  if (!session) return null;
  const {step,expanded,name}=session;
  const order:Tool[]=['measurements','results','electrical','llcr','force'];
  const main=order.filter(key=>key===primary || key==='results');
  const reader=(key:Tool)=><div key={key} className="report-import-section">{contents[key]}</div>;
  return <section className="report-step-import" aria-label="Data and references" ref={panel}
    onKeyDown={event=>{
      if (event.key==='Escape' && expanded && !event.defaultPrevented && !event.nativeEvent.isComposing &&
          !(event.target as Element).closest('[aria-modal=true],select')) close();
    }}>
    <div className="report-step-import-actions">
      <strong tabIndex={-1}>{name}{!expanded && ' · Import in progress'}</strong>
      <ActionButton icon={expanded?'chevron-down':'tools'} size="compact" onClick={()=>{
        if (expanded) return close(!session.changed);
        setSession({...session,tool:undefined,expanded:true});
      }}>{expanded?session.changed?'Minimize import':'Back to editing':'Resume import'}</ActionButton>
      {session.changed && <ActionButton icon="close" size="compact" variant="quiet" disabled={disabled}
        onClick={()=>close(true)}>Cancel import</ActionButton>}
    </div>
    <div hidden={!expanded} key={JSON.stringify([step.projectId,step.matrix,step.group,step.row,step.token,step.retest])}>
      {index<0 && <p role="alert">This step no longer matches the Matrix. Check the step before importing.</p>}
      {session.different && <p role="alert">Finish or cancel this import before starting one for another step.</p>}
      <button type="button" className="report-editor-link" onClick={addSource}>Add or review sources</button>
      <fieldset className="report-context-actions" disabled={disabled || index<0} onChangeCapture={changed}>
        <ImportStep.Provider value={index}>
          {main.sort((a,b)=>Number(b===primary)-Number(a===primary)).map(reader)}
          <details className="report-import-section"><summary>Other data tools</summary>
            {order.filter(key=>!main.includes(key)).map(reader)}
          </details>
        </ImportStep.Provider>
      </fieldset>
    </div>
  </section>;
}
