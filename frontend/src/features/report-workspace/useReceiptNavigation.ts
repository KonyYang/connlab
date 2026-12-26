import {useLayoutEffect,useRef,type RefObject} from 'react';
import type {StepLink} from './stepLink';
import type {EditedCell} from './ReportVisit';

type Destination='photos'|'method'|'comment';
export type ReceiptNavigate=(chapter:string,target?:StepLink,section?:Destination)=>void;

// Consume only the navigation which just took place. Never steal focus after
// another editor action or resolve a stale link against a different chapter.
export function useReceiptNavigation(activeId:string,viewport:RefObject<HTMLElement|null>,
    choose:(id:string,target?:StepLink)=>void,resume:(cell:EditedCell)=>void):ReceiptNavigate {
  const request=useRef<{id:string;target?:StepLink;section?:Destination} | undefined>(undefined);
  useLayoutEffect(()=>{
    const action=request.current;
    const chapter=viewport.current;
    request.current=undefined;
    if(!action || action.id!==activeId || !chapter || chapter.closest('[hidden],[inert]'))return;
    if(action.target){
      // Worksheet reconciles project, Matrix, group, row and full step token before focusing.
      resume({step:action.target,field:action.section==='comment'?'comment':'result'});
      return;
    }
    const selector=action.section==='photos'?'.sample-gallery, .sample-photos':
      action.section==='method'?'.rt-editor':undefined;
    const section=selector && chapter.querySelector<HTMLElement>(selector);
    const control=section && section.querySelector<HTMLElement>('button:enabled,textarea:enabled,select:enabled');
    const focus=control || chapter.querySelector<HTMLElement>('.report-editor-chapter-title') || chapter;
    focus.focus({preventScroll:true});
    (section || focus).scrollIntoView?.({block:'start',inline:'nearest'});
  });
  return (id,target,section)=>{
    request.current={id,target,section};
    choose(id,target);
  };
}
