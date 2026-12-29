import {describeCell,reviewItems} from './LocalEdits';
import type {Drafts} from './reportDrafts';
import {VerifiedReadContext} from './verifiedRead';
import {useCallback,useContext,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {useReportVisit,type EditedCell,type ReportActivity} from './ReportVisit';
import type {ReportMatrixStep} from '../../api/reportAuthoring';
import type {StepLink} from './stepLink';
import {hasStepIdentity} from './stepLink';

type Options={
  onActivity?:(activity:ReportActivity)=>void;
  revision:number;
  matrix:string;
  inResults:boolean | undefined;
  steps:ReportMatrixStep[];
  entries:Drafts;
  chapters?:import('../../api/reportChapters').ReportChapter[];
  equipment?:import('./equipmentRows').EquipmentRow[];
  dirty:boolean;
  problem?:string;
  pending?:string;
  saving:boolean;
  readFailed:boolean;
  lastReceipt?:{requestId:string;summary:string;revision:number};
};

export function useEditorHandoff({onActivity,revision,matrix,inResults,steps,entries,chapters,equipment,dirty,problem,pending,saving,readFailed,lastReceipt}:Options) {
  const active=useReportVisit()?.active ?? true;
  const returning=useContext(VerifiedReadContext)?.position?.cell;
  const [editing,setEditing]=useState<EditedCell|undefined>(returning);
  const [resumeCell,setResumeCell]=useState<EditedCell|undefined>(returning);
  const [restore,setRestore]=useState<{id:string;cell:EditedCell}>();
  const onResume=useCallback((cell:EditedCell)=>{
    setRestore(current=>current?.cell===cell ? undefined : current);
  },[]);
  const onCellEdit=useCallback((step:StepLink,field:EditedCell['field'])=>{
    setEditing(old=>old && !old.selection && sameCell(old,{step,field}) ? old : {step,field});
  },[]);
  const onCellLeave=useCallback((cell:EditedCell)=>{
    // Remember only a selection in the actual last edited field. Browsing
    // another step does not change where the report should resume.
    setEditing(old=>old && sameCell(old,cell)?cell:old);
  },[]);
  // Browsing does not replace Last edit. Save still returns to the cell
  // at which the user stopped typing or tabbed into the next column.
  const focused=useRef<EditedCell|undefined>(undefined);
  const atSave=useRef<EditedCell|undefined>(undefined);
  const onCellFocus=(cell:EditedCell)=>{focused.current=cell;};
  useLayoutEffect(()=>{
    if (saving && !pending) atSave.current=focused.current;
    if (inResults===false) focused.current=undefined;
  },[saving,pending,inResults]);
  const changes=useRef({cells:new Map<string,string>(),targets:new Map<string,StepLink>(),sequence:0});
  const recordInput=(cell:EditedCell,value:string)=>{
    const {group,row,token}=cell.step;
    changes.current.targets.set(JSON.stringify([group,row,token]),cell.step);
    const title=describeCell(steps,cell);
    if (title) changes.current.cells.set(title,value);
    changes.current.sequence++;
  };
  useLayoutEffect(()=>{
    if (lastReceipt?.revision===revision && !dirty && !pending && !saving) {
      changes.current.cells.clear();
      changes.current.targets.clear();
    }
  },[revision,lastReceipt,dirty,pending,saving]);
  const sequence=changes.current.sequence;
  const review=useMemo(()=>problem || pending ? reviewItems(entries,steps,revision,changes.current.cells,sequence,
    [...changes.current.targets.values()],equipment,chapters) : undefined,
    [problem,pending,entries,steps,revision,sequence,chapters,equipment]);
  const identity=lastReceipt?.requestId;
  const saved=!dirty && lastReceipt?.revision===revision ? lastReceipt.summary : undefined;
  const label=editing && describeCell(steps,editing);
  // A new Word output temporarily has no outline. Keep the last known
  // chapter until that output has actually been read.
  const previous=useRef({active,identity,inResults});
  useLayoutEffect(()=>{
    const returning=active && !previous.current.active && !hasStepIdentity(window.location.search);
    const applied=identity && identity!==previous.current.identity;
    const results=inResults ?? previous.current.inResults;
    previous.current={active,identity,inResults:results};
    const next=applied ? atSave.current ?? editing : editing;
    if ((returning || applied) && active && !pending && !problem && results && next?.step.matrix===matrix) {
      const cell={...next};
      setResumeCell(cell);
      if (applied && identity) setRestore({id:identity,cell});
    }
    if (!active || inResults===false) setResumeCell(undefined);
  },[active,identity,editing,pending,problem,inResults,matrix]);
  useLayoutEffect(()=>{
    onActivity?.({editing,label,review,pending,problem,saved,dirty,saving,readFailed});
  },[onActivity,editing,label,review,pending,problem,saved,dirty,saving,readFailed]);
  // Keep the verified write distinct from readiness for the next keystroke.
  // Only the editor that received this request's target can complete the handoff.
  const restoring=active && !problem && !pending && !!restore && restore.cell===resumeCell &&
    restore.id===identity && lastReceipt?.revision===revision;
  return {resumeCell,restoring,onResume,onCellFocus,onCellLeave,recordInput,onCellEdit,setResumeCell,editing,label};
}

function sameCell(a:EditedCell,b:EditedCell) {
  const x=a.step,y=b.step;
  return a.field===b.field && x.projectId===y.projectId && x.matrix===y.matrix &&
    x.group===y.group && x.row===y.row && x.token===y.token && x.retest===y.retest;
}
