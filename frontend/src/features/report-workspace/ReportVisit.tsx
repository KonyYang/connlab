import {createContext, useContext, useMemo, useState, useRef, type ReactNode, type Dispatch, type SetStateAction} from 'react';
import type {StepLink} from './stepLink';
import './reportVisit.css';

export type EditedCell = {
  step:StepLink;field:'result'|'comment';
  selection?:{text:string;start:number;end:number;direction:HTMLTextAreaElement['selectionDirection']};
};
export type ReportActivity = {
  quiet?:boolean;
  editing?:EditedCell;
  label?:string;
  review?:import('./LocalEdits').LocalReview;
  pending?:string;
  holdTarget?:boolean;
  problem?:string;
  saved?:string;
  dirty?:boolean;
  saving?:boolean;
  readFailed?:boolean;
};
type WorksheetChoices={scope:string;quick?:boolean;joint?:boolean};
type Visit = {
  choices:[WorksheetChoices, Dispatch<SetStateAction<WorksheetChoices>>];
  active:boolean;
  resume:{current:boolean};
  activity:ReportActivity;
  publish:(next:ReportActivity)=>void;
};
const VisitContext=createContext<Visit|null>(null);
export const useReportVisit=()=>useContext(VisitContext);

// A save replaces the worksheet component. Retain the operator's choices,
// never a decision or a suggestion, inside this visit and Matrix only.
export function useWorksheetChoice(scope:string,mode:'quick'|'joint') {
  const visit=useReportVisit();
  const local=useState<WorksheetChoices>({scope});
  const [options,change]=visit?.choices ?? local;
  const value=options.scope===scope ? options[mode] : undefined;
  return [value ?? (mode==='joint'),(next:boolean)=>change(prev=>({
    ...(prev.scope===scope ? prev : {scope}),[mode]:next,
  }))] as const;
}

// Owned by one project route, never shared across windows or persisted.
// A pending request includes File objects and cannot be rebuilt from a URL.
export function ReportVisit({active,report,children}:{active:boolean;report:ReactNode;children:ReactNode}) {
  const resume=useRef(false);
  const [visited,setVisited]=useState(active);
  const [activity,publish]=useState<ReportActivity>({});
  if (active && !visited) setVisited(true);
  const [choices,change]=useState<WorksheetChoices>({scope:''});
  const value=useMemo<Visit>(()=>({active,activity,publish,resume,choices:[choices,change]}),[active,activity,choices]);
  return <VisitContext.Provider value={value}>
    {(active || visited) && <div className="report-visit" hidden={!active} inert={!active}>{report}</div>}
    {!active && children}
  </VisitContext.Provider>;
}

export function ReportHandoff({open}:{open:()=>void}) {
  const visit=useReportVisit();
  if (!visit || visit.active) return null;
  const {pending,problem,saved,saving,dirty,editing}=visit.activity;
  const warning=pending?'Save status unknown. Check the receipt before saving again.':problem;
  const text=warning || (visit.activity.quiet ? undefined : saving?'Saving report…':dirty?'Unsaved changes in Report.':saved);
  if (!text && !editing) return null;
  return <div className={'report-handoff'+(warning?' has-risk':'')} role={warning?'alert':'status'}>
    <strong>Report</strong><span>{text}</span>
    {visit.activity.label && <span>Last edit · {visit.activity.label}</span>}
    {pending && <small>Request {pending}</small>}
    <button type="button" className="report-editor-link" onClick={()=>{
      visit.resume.current=!!editing && !warning && !saving;
      open();
    }}>
      {pending?'Return to Report':warning?'Review report':editing?'Resume editing':'Open report'}
    </button>
  </div>;
}
