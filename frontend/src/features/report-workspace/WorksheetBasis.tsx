import {useEffect, useLayoutEffect, useRef, useState} from 'react';
import {createPortal} from 'react-dom';
import {getWorksheetBasis,type StepBasis} from '../../api/worksheetBasis';
import type {WorksheetMeasurement} from '../../api/resultsWorksheet';
import {ActionButton} from '../../components/common/Actions';
import type {StepLink} from './stepLink';
import {BasisComparison} from './BasisComparison';
import {fieldVisible,revealWorksheetField} from './worksheetViewport';
import {useManagementRevision} from './TestedProgress';
import './worksheetBasis.css';

type Props={
  step:StepLink;basis:string;result:string;comment:string;autoOpen:boolean;
  onVisit?:()=>void;measurement?:WorksheetMeasurement;version?:number;review?:string;
  input?:{current:HTMLTextAreaElement|null};
};

function matches(data:StepBasis,step:StepLink,basis:string) {
  return data.project_id===step.projectId && data.matrix_id===step.matrix && data.group_id===step.group &&
    data.row_id===step.row && data.step_token===step.token && data.basis===basis &&
    (!step.retest || data.rounds.some(round=>round.state==='request' && round.id===step.retest));
}

function scrollPosition(target:HTMLElement) {
  const positions:[HTMLElement,number,number][]=[];
  for (let node:HTMLElement|null=target;node;node=node.parentElement) {
    if (node.scrollHeight>node.clientHeight || node.scrollWidth>node.clientWidth)
      positions.push([node,node.scrollLeft,node.scrollTop]);
  }
  return {target,positions};
}

function remember(input:Props['input'],last?:ReturnType<typeof scrollPosition>) {
  const target=input?.current?.isConnected && input.current.closest('tr.is-target') ? input.current : document.activeElement;
  if (!(target instanceof HTMLElement)) return;
  const selection=target instanceof HTMLTextAreaElement
    ? [target.selectionStart,target.selectionEnd,target.selectionDirection] as const : undefined;
  const chapter=target.closest<HTMLElement>('.report-editor-detail');
  const width=chapter?.clientWidth;
  const height=chapter?.clientHeight;
  const {positions}=last?.target===target && chapter && target instanceof HTMLTextAreaElement &&
    !fieldVisible(target,chapter) ? last : scrollPosition(target);
  return ()=>{
    if (!target.isConnected || document.querySelector('dialog[open]')) return;
    target.focus({preventScroll:true});
    if (selection && target instanceof HTMLTextAreaElement) target.setSelectionRange(...selection);
    positions.forEach(([el,x,y])=>{el.scrollLeft=x;el.scrollTop=y;});
    if (!chapter || !(target instanceof HTMLTextAreaElement) || document.activeElement!==target) return;
    if (!fieldVisible(target,chapter)) revealWorksheetField(target,chapter);
    if (width!==chapter.clientWidth || height!==chapter.clientHeight) {
      // The modal may have spanned a desktop / compact layout change.
      // Wait for the sticky header to settle, without taking focus back.
      requestAnimationFrame(()=>{
        if (document.activeElement===target && !document.querySelector('dialog[open],[aria-modal="true"]'))
          revealWorksheetField(target,chapter);
      });
    }
  };
}

export function WorksheetBasis(props:Props) {
  const [show,open]=useState(false);
  const visited=useRef(false);
  const restore=useRef<ReturnType<typeof remember>>(undefined);
  const trigger=useRef<HTMLButtonElement>(null);
  const last=useRef<ReturnType<typeof scrollPosition>>(undefined);
  // Reaching the tools below a long worksheet scrolls the input out of sight
  // before the click arrives. Keep the most recent visible position of that cell.
  useLayoutEffect(()=>{
    const chapter=trigger.current?.closest<HTMLElement>('.report-editor-detail');
    if (!chapter) return;
    const editor=chapter.closest('.report-editor') ?? chapter;
    const capture=()=>{
      const field=props.input?.current;
      if (field && field===document.activeElement && field.closest('tr.is-target') && fieldVisible(field,chapter))
        last.current=scrollPosition(field);
    };
    capture();
    editor.addEventListener('scroll',capture,true);
    editor.addEventListener('focusin',capture);
    return ()=>{
      editor.removeEventListener('scroll',capture,true);
      editor.removeEventListener('focusin',capture);
    };
  },[props.input]);
  const launch=()=>{
    restore.current=remember(props.input,last.current);
    open(true);
  };
  useEffect(()=>{
    if (!props.autoOpen) {visited.current=false;return;}
    if (visited.current || document.querySelector('dialog[open]')) return;
    visited.current=true;
    props.onVisit?.();
    launch();
  },[props.autoOpen]);
  return <>
    <ActionButton ref={trigger} icon="reports" size="compact" variant="quiet"
      onMouseDown={event=>event.preventDefault()} onClick={launch}>Engineering basis</ActionButton>
    {show && createPortal(<Comparison {...props} close={()=>{
      open(false);
      restore.current?.();
    }}/>,document.body)}
  </>;
}

function Comparison({step,basis,result,comment,measurement,version,review,close}:Props & {close:()=>void}) {
  const panel=useRef<HTMLDialogElement>(null);
  const [data,setData]=useState<StepBasis>();
  const [problem,setProblem]=useState('');
  const [attempt,retry]=useState(0);
  const management=useManagementRevision();
  const {projectId,matrix,group,row,token,retest}=step;
  useLayoutEffect(()=>{
    const el=panel.current!;
    el.showModal();
    return ()=>el.close();
  },[]);
  useEffect(()=>{
    const request=new AbortController();
    setData(undefined);
    setProblem('');
    getWorksheetBasis(projectId,matrix,{group_id:group,row_id:row,step_token:token},request.signal).then(response=>{
      if (request.signal.aborted) return;
      if (!matches(response,step,basis)) {
        setProblem('The Word file, Matrix step or retest changed. Reopen this step from Workbench.');
      } else setData(response);
    }).catch(()=>{
      if (!request.signal.aborted) setProblem('Unable to verify the engineering basis. Check this step and retry.');
    });
    return ()=>request.abort();
  },[projectId,matrix,group,row,token,retest,basis,version,review,management,attempt]);
  function back() {
    panel.current?.close();
    close();
  }
  return <dialog ref={panel} className="c6-basis" aria-label="Engineering basis"
    onCancel={event=>{event.preventDefault();back();}}
    onKeyDown={event=>{
      event.stopPropagation();
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase()==='s') event.preventDefault();
    }}>
    <header><strong>Engineering basis · Step {token}</strong>
      <ActionButton variant="quiet" size="compact" icon="refresh" onClick={()=>retry(n=>n+1)}>Refresh</ActionButton>
      <ActionButton size="compact" onClick={back}>Back to step</ActionButton>
    </header>
    <div className="c6-basis-body">
      {problem?<p role="alert" className="c6-basis-warning">{problem}</p>:data?
        <BasisComparison data={data} input={{result,comment}} measurement={measurement}/>:
        <p role="status">Checking the Matrix and Word…</p>}
    </div>
  </dialog>;
}
