import {useId,useLayoutEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {ActionBar,ActionButton,IconButton} from '../../components/common/Actions';
import type {ReportEdition,ReportStepPlan,StepChange} from '../../api/reportStepPlan';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {WorksheetPlan,WorksheetRow} from '../../api/resultsWorksheet';
import {ReportPlanEditor} from './ReportPlanEditor';
import {UiIcon} from '../../components/common/UiIcon';
import {StepPanel} from './StepPanel';
import {ExecutionStructure} from './ExecutionStructure';
import {useTestedStep} from './TestedProgress';
import {rowKey,type Entry,type Row,type WorksheetEdits} from './worksheetEdits';
import type {StepLink} from './stepLink';

type Action=StepChange['action']|'duplicate'|'append'|'structure';
type StepOptions={removeDetailId?:string;position?:number};
const keepLastStep='Keep at least one step in this group. To remove the group, use Matrix.';
export type StepOperation=StepOptions & {action:Action;anchor:HTMLElement;value:Row;step:WorksheetRow};
export type StepActions={
  group:string;number:number;total:number;nextDetail:number;
  planBlocked?:string;
  detailsBlocked?:string;
  launch:(action:Action,anchor:HTMLElement,options?:StepOptions)=>void;
};

export function protectedDetailReason(saved?:Entry['saved']) {
  if (saved?.decision || saved?.temperature_basis || saved?.retest_review || saved?.measurement_id || saved?.excluded_from_execution)
    return 'This step has protected results. Review the original record in Details first.';
}

export function useStepMenu() {
  const button=useRef<HTMLButtonElement>(null);
  const [shown,show]=useState<'plan'|'blocked'>();
  const contextMenu=(event:React.MouseEvent<HTMLTableRowElement>)=>{
    const target=event.target as HTMLElement;
    if (!button.current || !event.currentTarget.contains(target) ||
        target.closest('input,textarea,select,[contenteditable],a,button:not(.rs-number):not(.rs-parent-test)')) return;
    event.preventDefault();
    button.current.focus({preventScroll:true});
    show('plan');
  };
  return {button,shown,show,contextMenu};
}

export function StepControls({token,open,busy,popup}:{
  token:string;open:StepActions;busy?:boolean;popup:ReturnType<typeof useStepMenu>;
}) {
  const waiting=busy?'Wait for this step to finish saving, then try again.':undefined;
  const plan=waiting || open.planBlocked;
  const removal=plan || (open.total===1?keepLastStep:undefined);
  const details=waiting || open.detailsBlocked;
  const {button,shown,show}=popup;
  const add=useRef<HTMLButtonElement>(null);
  const menu=useRef<HTMLDivElement>(null);
  const id=useId();
  const substep='Add substep '+token+'-'+open.nextDetail;
  const anchor=shown==='blocked'?add:button;
  useLayoutEffect(()=>{
    const trigger=anchor.current;
    const panel=menu.current;
    if (!shown || !trigger || !panel) return;
    if (shown==='blocked' && !details) {show(undefined);return;}
    const position=()=>{
      const rect=trigger.getBoundingClientRect();
      panel.style.left=Math.max(6,Math.min(rect.left,window.innerWidth-panel.offsetWidth-8))+'px';
      panel.style.top=Math.max(6,rect.bottom+panel.offsetHeight+8>window.innerHeight?
        rect.top-panel.offsetHeight-3:rect.bottom+3)+'px';
    };
    function leave(event:Event) {
      if (!panel!.contains(event.target as Node) && !trigger!.contains(event.target as Node)) show(undefined);
    }
    position();
    (panel.querySelector<HTMLButtonElement>('button:enabled') ?? panel).focus({preventScroll:true});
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
  },[shown,plan,details,anchor,show]);
  const {number,total}=open;
  const label='Group step '+token+' actions';
  function item(text:string,action:Action,position?:number,reason?:string) {
    return <button type="button" disabled={!!(plan || reason)} title={plan || reason} onClick={()=>{
      show(undefined);
      if (button.current) open.launch(action,button.current,{position});
    }}>{text}</button>;
  }
  return <>
    <button type="button" className="rs-number" ref={button} aria-label={label}
      title="Group step actions · Click or right-click" aria-expanded={shown==='plan'}
      aria-controls={shown==='plan'?id:undefined} onClick={()=>show(shown==='plan'?undefined:'plan')}
      onKeyDown={e=>{
        if (e.key==='ArrowDown' || e.key==='ContextMenu' || (e.shiftKey && e.key==='F10')) {
          e.preventDefault();show('plan');
        }
      }}>{token}<UiIcon name="chevron-down"/></button>
    <IconButton ref={add} icon="plus" className="rs-plus" label={substep} title={details || substep+' · Chapter 6 only'}
      variant="quiet" aria-disabled={!!details} aria-describedby={shown==='blocked'?id:undefined}
      onClick={e=>details?show(shown==='blocked'?undefined:'blocked'):open.launch('append',e.currentTarget)}/>
    <IconButton icon="trash" className="rs-remove" variant="quiet" label={'Remove test step '+token}
      title={removal || 'Delete group step '+token+' from Matrix and Chapters 4–6'} disabled={!!removal}
      onClick={event=>open.launch('remove',event.currentTarget)}/>
    {shown && createPortal(<div ref={menu} id={id} role="group" aria-label={shown==='plan'?label:substep}
      tabIndex={-1} className="rs-step-menu" onKeyDown={event=>{
        if (event.key==='Escape') {event.preventDefault();event.stopPropagation();show(undefined);anchor.current?.focus();}
        if (event.key==='ArrowDown' || event.key==='ArrowUp') {
          event.preventDefault();
          const items=Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('button:enabled'));
          const index=items.findIndex(b=>b===event.target);
          if (items.length) items[(index+(event.key==='ArrowDown'?1:-1)+items.length)%items.length].focus();
        }
      }}>
      {shown==='plan'?<>
        <span>{open.group} · Step {token}</span>
        {item('Insert above','insert',number)}
        {item('Insert below','insert',number+1)}
        {item('Duplicate step','duplicate')}
        {item('Move up','move',number-1,number===1?'Already first in this group.':undefined)}
        {item('Move down','move',number+1,number===total?'Already last in this group.':undefined)}
        {item('Delete step','remove',undefined,removal)}
        {removal && <small>{removal}</small>}
      </>:<small>{details}</small>}
    </div>,document.body)}
  </>;
}

export function PlanActions({open,details=false}:{open:StepActions;details?:boolean}) {
  const disabled=!!open.planBlocked;
  const removal=open.planBlocked || (open.total===1?keepLastStep:undefined);
  return <ActionBar label="Test step actions">
    {details && <ActionButton size="compact" disabled={!!open.detailsBlocked} icon="edit"
      onClick={e=>open.launch('structure',e.currentTarget)}>Edit execution details</ActionButton>}
    {details && open.detailsBlocked && open.detailsBlocked!==open.planBlocked && <small>{open.detailsBlocked}</small>}
    <ActionButton size="compact" variant="quiet" disabled={disabled}
      onClick={e=>open.launch('edit',e.currentTarget)}>Edit test step</ActionButton>
    <ActionButton size="compact" variant="quiet" disabled={disabled || open.total===1}
      onClick={e=>open.launch('move',e.currentTarget)}>Move test step</ActionButton>
    <ActionButton size="compact" variant="quiet" disabled={disabled} title="Copy plan fields only"
      onClick={e=>open.launch('duplicate',e.currentTarget)}>Duplicate test step</ActionButton>
    <ActionButton size="compact" variant="quiet" disabled={!!removal}
      onClick={e=>open.launch('remove',e.currentTarget)}>Remove test step</ActionButton>
    {removal && <small>{removal}</small>}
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
      return <StepPanel anchor={anchor} close={close} busy={false} title="Add substep">
        <span role="status">Saving the current result…</span>
        <ActionButton size="compact" variant="quiet" onClick={close}>Cancel</ActionButton>
      </StepPanel>;
    const reason=edits.detailsBlocked || protectedDetailReason(current?.saved) ||
      (current?.status && !current.detailWrite?'Finish saving the current result first.':undefined);
    return <ExecutionStructure {...{step,plan,edits,anchor,close}} entry={current} value={current?.value ?? value}
      removeDetailId={operation.removeDetailId}
      tested={row?.effective_tested ?? row?.state==='tested'} blocked={reason} append={action==='append'}/>;
  }
  const {project_id:project,matrix_id:matrix}=plan;
  return <ReportPlanEditor {...{project,matrix,anchor,close,blocked,report}}
    origin={{kind:'step',position:operation.position,revision:plan.revision,step:value,action:action==='duplicate'?'insert':action,copy:action==='duplicate'}}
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
