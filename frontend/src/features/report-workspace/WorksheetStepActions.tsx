import {useId,useLayoutEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {ActionBar,ActionButton,IconButton} from '../../components/common/Actions';
import type {ReportEdition,ReportStepPlan,StepChange} from '../../api/reportStepPlan';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {WorksheetPlan,WorksheetRow} from '../../api/resultsWorksheet';
import {ReportPlanEditor} from './ReportPlanEditor';
import {StepPanel} from './StepPanel';
import {ExecutionStructure} from './ExecutionStructure';
import {useTestedStep} from './TestedProgress';
import {rowKey,type Row,type WorksheetEdits} from './worksheetEdits';
import type {StepLink} from './stepLink';

type Action=StepChange['action']|'duplicate'|'append'|'structure';
export type StepOperation={action:Action;anchor:HTMLElement;value:Row;step:WorksheetRow};
export type LaunchStep=(action:Action,anchor:HTMLElement)=>void;

export function StepPlus({token,open,disabled}:{
  token:string;open:LaunchStep;disabled:boolean;
}) {
  const button=useRef<HTMLButtonElement>(null);
  const menu=useRef<HTMLDivElement>(null);
  const [shown,show]=useState(false);
  const id=useId();
  useLayoutEffect(()=>{
    const anchor=button.current;
    const panel=menu.current;
    if (!shown || !anchor || !panel) return;
    const position=()=>{
      const rect=anchor.getBoundingClientRect();
      panel.style.left=Math.max(6,Math.min(rect.left,window.innerWidth-panel.offsetWidth-8))+'px';
      panel.style.top=Math.max(6,rect.bottom+panel.offsetHeight+8>window.innerHeight?
        rect.top-panel.offsetHeight-3:rect.bottom+3)+'px';
    };
    function leave(event:Event) {
      if (!panel!.contains(event.target as Node) && !anchor!.contains(event.target as Node)) show(false);
    }
    position();
    panel.querySelector('button')?.focus({preventScroll:true});
    window.addEventListener('scroll',position,true);
    window.addEventListener('resize',position);
    document.addEventListener('pointerdown',leave,true);
    document.addEventListener('focusin',leave,true);
    return ()=>{
      window.removeEventListener('scroll',position,true);
      window.removeEventListener('resize',position);
      document.removeEventListener('pointerdown',leave,true);
      document.removeEventListener('focusin',leave,true);
    };
  },[shown]);
  function launch(action:Action) {
    show(false);
    if (button.current && !disabled) open(action,button.current);
  }
  return <>
    <IconButton ref={button} icon="plus" className="rs-plus" label={'Add at step '+token} title="Insert test step or add execution detail"
      variant="quiet" aria-expanded={shown} aria-controls={shown?id:undefined} disabled={disabled} onClick={()=>show(!shown)}/>
    {shown && createPortal(<div ref={menu} id={id} role="group" aria-label={'Add at step '+token}
      className="rs-add-menu" onKeyDown={event=>{
        if (event.key==='Escape') {event.preventDefault();event.stopPropagation();show(false);button.current?.focus();}
        if (event.key==='ArrowDown' || event.key==='ArrowUp') {
          event.preventDefault();
          const items=event.currentTarget.querySelectorAll('button');
          items[event.target===items[0]?1:0].focus();
        }
      }}>
      <button type="button" onClick={()=>launch('insert')}>Insert test step<small>Update Matrix and Chapters 4–6</small></button>
      <button type="button" onClick={()=>launch('append')}>Add execution detail<small>Expand this step in Chapter 6</small></button>
    </div>,document.body)}
  </>;
}

export function PlanActions({open,disabled,details=false}:{open:LaunchStep;disabled:boolean;details?:boolean}) {
  return <ActionBar label="Test step actions">
    {details && <ActionButton size="compact" disabled={disabled} icon="edit"
      onClick={e=>open('structure',e.currentTarget)}>Edit execution details</ActionButton>}
    <ActionButton size="compact" variant="quiet" disabled={disabled}
      onClick={e=>open('edit',e.currentTarget)}>Edit test step</ActionButton>
    <ActionButton size="compact" variant="quiet" disabled={disabled}
      onClick={e=>open('move',e.currentTarget)}>Move test step</ActionButton>
    <ActionButton size="compact" variant="quiet" disabled={disabled} title="Copy plan fields only"
      onClick={e=>open('duplicate',e.currentTarget)}>Duplicate test step</ActionButton>
    <ActionButton size="compact" variant="quiet" disabled={disabled}
      onClick={e=>open('remove',e.currentTarget)}>Remove test step</ActionButton>
  </ActionBar>;
}

type Props={
  flush?:(signal:AbortSignal)=>Promise<void>;
  operation:StepOperation;plan:WorksheetPlan;edits:WorksheetEdits;blocked?:string;
  report?:ReportEdition;close:()=>void;applied:(target:StepLink,next:ReportStepPlan,report?:ReportAuthoringState)=>void;
};
export function WorksheetStepEditor({operation,plan,edits,report,blocked,close,applied,flush}:Props) {
  const {value,step,anchor,action}=operation;
  const current=edits.snapshot.get(rowKey(value));
  const {row}=useTestedStep(rowKey(value));
  if (action==='append' || action==='structure') {
    if (!current?.detailWrite && (current?.status==='pending' || current?.status==='saving'))
      return <StepPanel anchor={anchor} close={close} busy={false} title="Add execution detail">
        <span role="status">Saving the current result…</span>
        <ActionButton size="compact" variant="quiet" onClick={close}>Cancel</ActionButton>
      </StepPanel>;
    const unsafe=current?.saved?.decision || current?.saved?.temperature_basis ||
      current?.saved?.retest_review || current?.saved?.measurement_id || current?.saved?.excluded_from_execution;
    const reason=unsafe?'This step has protected results. Review the original record in Details first.':
      current?.status && !current.detailWrite?'Finish saving the current result first.':undefined;
    return <ExecutionStructure {...{step,plan,edits,anchor,close}} entry={current} value={current?.value ?? value}
      tested={row?.effective_tested ?? row?.state==='tested'} blocked={reason} append={action==='append'}/>;
  }
  const {project_id:project,matrix_id:matrix}=plan;
  return <ReportPlanEditor {...{project,matrix,anchor,close,blocked,report}}
    origin={{kind:'step',revision:plan.revision,step:value,action:action==='duplicate'?'insert':action,copy:action==='duplicate'}}
    begin={async()=>{
      await flush?.(new AbortController().signal);
      if (edits.matrixMoved || !edits.beginApply(edits.snapshot))
        throw new Error('Finish saving the outstanding result or resolve its conflict, then apply this change.');
      return ()=>edits.finishApply();
    }}
    applied={(next,updated)=>{
      const group=next.groups.find(g=>g.id===(next.target?.group_id ?? value.group_id));
      const nearby=group?.steps[Math.max(0,Math.min((group.steps.length-1),Number.parseInt(step.token,10)-1))] ?? group?.steps[0];
      const row=next.target?.row_id ?? nearby?.row_id;
      const token=next.target?.step_token ?? nearby?.token;
      if (!group || !row || !token) throw new Error('The change was saved. Reopen the current Matrix before editing again.');
      close();
      applied({projectId:project,matrix:next.matrix_id,group:group.id,row,token},next,updated);
    }}/>;
}
