import {useLayoutEffect,useRef,useState,type RefObject} from 'react';
import {ActionButton} from '../../components/common/Actions';

// Only repeat an issue at group level if the engineer cannot see it. Filtering
// must not let a hidden row take focus or acquire a signature.
export function WorksheetAttention({grid,group,go}:{
  grid:RefObject<HTMLDivElement|null>;group:string;go:(index:number)=>void;
}) {
  const [issues,setIssues]=useState<number[]>([]);
  const last=useRef<number|undefined>(undefined);
  useLayoutEffect(()=>{
    const root=grid.current;
    if (!root) return;
    last.current=undefined;
    const region=root.closest<HTMLElement>('.report-editor-detail');
    let frame=0;
    const measure=()=>{
      frame=0;
      const problems=[...root.querySelectorAll<HTMLElement>('tr[data-attention=true]:not([hidden])')];
      if (problems.length===1) {
        const issue=problems[0].querySelector<HTMLElement>('.c6-direct-problem')!;
        const bounds=issue.getBoundingClientRect();
        const table=root.getBoundingClientRect();
        const header=root.querySelector('thead')?.getBoundingClientRect();
        const chapter=region?.getBoundingClientRect();
        if (bounds.top>=Math.max(0,header?.bottom??0,table.top,chapter?.top??0) &&
          bounds.bottom<=Math.min(innerHeight,table.bottom,chapter?.bottom??Infinity)) problems.length=0;
      }
      const indices=problems.map(row=>Number(row.dataset.stepIndex));
      setIssues(previous=>previous.join(',')===indices.join(',')?previous:indices);
    };
    const schedule=()=>{if(!frame)frame=requestAnimationFrame(measure);};
    const changed=new MutationObserver(schedule);
    changed.observe(root,{subtree:true,childList:true,attributes:true,attributeFilter:['data-attention','hidden']});
    const resize=typeof ResizeObserver==='function'?new ResizeObserver(schedule):undefined;
    resize?.observe(root);
    window.addEventListener('scroll',schedule,true);
    window.addEventListener('resize',schedule);
    measure();
    return ()=>{
      changed.disconnect();
      resize?.disconnect();
      cancelAnimationFrame(frame);
      window.removeEventListener('scroll',schedule,true);
      window.removeEventListener('resize',schedule);
    };
  },[grid,group]);
  return issues.length ? <ActionButton variant="quiet" size="compact" icon="arrow-right" onClick={()=>{
    const next=issues.find(i=>i>(last.current??-1))??issues[0];
    last.current=next;
    go(next);
  }}>{issues.length} to review</ActionButton> : null;
}
