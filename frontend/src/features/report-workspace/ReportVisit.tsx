import {createContext, useContext, useMemo, useState, useRef, type ReactNode} from 'react';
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
type Visit = {
  active:boolean;
  resume:{current:boolean};
  activity:ReportActivity;
  publish:(next:ReportActivity)=>void;
};
const VisitContext=createContext<Visit|null>(null);
export const useReportVisit=()=>useContext(VisitContext);

// Owned by one project route, never shared across windows or persisted.
// A pending request includes File objects and cannot be rebuilt from a URL.
export function ReportVisit({active,report,children}:{active:boolean;report:ReactNode;children:ReactNode}) {
  const resume=useRef(false);
  const [visited,setVisited]=useState(active);
  const [activity,publish]=useState<ReportActivity>({});
  if (active && !visited) setVisited(true);
  const value=useMemo<Visit>(()=>({active,activity,publish,resume}),[active,activity]);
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
