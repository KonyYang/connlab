import {createContext, useContext, useLayoutEffect, useRef, useState, type ReactNode} from 'react';
import {createPortal} from 'react-dom';
import {MeasurementImport} from './MeasurementImport';
import type {StepLink} from './stepLink';

type Session = {step:StepLink; stepOnly:boolean; minimized:boolean};
type Actions = {
  close:(reload:boolean)=>void;
  snapshot:(failed:boolean)=>void;
  disabled:boolean;
};
type Host = {
  session?:Session;
  launch:(step:StepLink, stepOnly:boolean)=>void;
  actions:{current?:Actions};
  element:HTMLDivElement;
  writing:boolean;
  cancel:()=>void;
};
const Context=createContext<Host|undefined>(undefined);
export const useWorksheetImport=()=>useContext(Context);

// Keep file handles and unadopted review input inside the report visit. Only
// a successful measurement write is evidence. The host never submits the tool.
export function WorksheetImportHost({project,matrix,children}:{
  project:string;matrix?:string;children:ReactNode;
}) {
  return <ImportOwner key={project} project={project} matrix={matrix}>{children}</ImportOwner>;
}

function ImportOwner({project,matrix,children}:{project:string;matrix?:string;children:ReactNode}) {
  const [session,set]=useState<Session>();
  const [element]=useState(()=>document.createElement('div'));
  const [writing,block]=useState(false);
  const [disabled,lock]=useState(false);
  const actions=useRef<Actions|undefined>(undefined);
  const changed=!!(matrix && session && matrix!==session.step.matrix);
  function launch(step:StepLink,stepOnly:boolean) {
    if (step.projectId!==project) return;
    set(prev=>prev?{...prev,minimized:false}:{step,stepOnly,minimized:false});
  }
  function close(reload:boolean) {
    set(undefined);
    block(false);
    actions.current?.close(reload);
  }
  function cancel() {
    if (session?.minimized && !writing) set(undefined);
  }
  return <Context.Provider value={{session,launch,actions,element,writing,cancel}}>
    <LockContext.Provider value={lock}>{children}</LockContext.Provider>
    {session && createPortal(<MeasurementImport project={project} matrix={session.step.matrix}
      step={session.step} stepOnly={session.stepOnly} disabled={disabled || changed}
      minimize={reload=>{
        set({...session,minimized:true});
        actions.current?.close(reload);
      }} changed={changed} onWrite={block}
      snapshot={failed=>actions.current?.snapshot(failed)} close={close}/>,element)}
  </Context.Provider>;
}

const LockContext=createContext<(disabled:boolean)=>void>(()=>undefined);

export function WorksheetImportSlot(props:Actions) {
  const target=useRef<HTMLDivElement>(null);
  const host=useWorksheetImport();
  const lock=useContext(LockContext);
  const {actions,element,session}=host ?? {};
  const active=session && !session.minimized;
  useLayoutEffect(()=>{
    if (!actions) return;
    actions.current=props;
    return ()=>{actions.current=undefined;};
  });
  useLayoutEffect(()=>lock(props.disabled),[lock,props.disabled]);
  useLayoutEffect(()=>{
    if (!active || !element || !target.current) return;
    target.current.append(element);
    const panel=element.querySelector<HTMLElement>('.c6m');
    panel?.focus({preventScroll:true});
    panel?.scrollIntoView?.({block:'nearest'});
    return ()=>{element.remove();};
  },[active,element]);
  return active?<div ref={target}/>:null;
}
