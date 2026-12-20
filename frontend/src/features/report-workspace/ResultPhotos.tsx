import {useLayoutEffect, useRef, useState, type RefObject} from 'react';
import {saveGroupPhotos, type ReportAuthoringState} from '../../api/reportAuthoring';
import type {ReportChapter} from '../../api/reportChapters';
import type {WorksheetGroup} from '../../api/resultsWorksheet';
import type {PhotoPlan} from '../../api/sampleGallery';
import type {ChapterHandle} from './WordChapterEditor';
import {clearPending, keepPending, readPending} from './pendingChapter';
import {SampleGallery} from './SampleGallery';

import type {ReportDrafts} from './reportDrafts';
type Draft={id:string; matrix:string; chapter:string; output:string; revision:number; plan:PhotoPlan};
type Options={
  drafts?:ReportDrafts; state:ReportAuthoringState; pending:ReturnType<typeof readPending>;
  saveRef:RefObject<ChapterHandle|null>; onDirtyChange:(dirty:boolean)=>void;
  onChanged:(next:ReportAuthoringState)=>void; clear:()=>void;
  beginOperation:()=>null|(()=>void);
};

function samePlan(a:PhotoPlan,b:PhotoPlan) {
  if (a.groups.some(group=>group.photos.some(item=>item.file))) return false;
  // Undo and four quarter turns must not create another Word revision.
  const body=(plan:PhotoPlan)=>JSON.stringify(plan.groups,(key,value)=>key==='rotation_degrees' && !value?undefined:value);
  return body(a)===body(b);
}

export function useResultPhotos({state,pending,drafts,saveRef,onDirtyChange,onChanged,clear,beginOperation}:Options) {
  const {project_id:project,revision,context:{matrix_id:matrix}}=state;
  const output=state.outputs.at(-1)!.output_id;
  const [draft,setDraft]=useState<Draft|undefined>(()=>!drafts && pending?.photoGroup && pending.photoPlan
    ? {...pending.photoGroup,chapter:pending.chapter,revision:pending.revision,output:pending.output,plan:pending.photoPlan}
    : undefined);
  const token=useRef(draft ? pending?.token : undefined);
  const [ready,setReady]=useState(false);
  const [problem,setProblem]=useState('');
  const [storageError,setStorageError]=useState(false);
  const [busy,setBusy]=useState(false);
  const active=useRef(false);
  const dirty=!!draft;
  const current=ready && !!draft && draft.output===output && draft.revision===revision && draft.matrix===matrix;
  const canSave=current && !draft.plan.groups.some(group=>group.photos.some(item=>item.missing_file));
  useLayoutEffect(()=>{active.current=true;return ()=>{active.current=false;};},[]);
  useLayoutEffect(()=>{
    if (!dirty) return;
    onDirtyChange(true);
    return ()=>onDirtyChange(false);
  },[dirty,onDirtyChange]);

  function discard() {
    try {
      clearPending(project,token.current);
      token.current=undefined;
      setStorageError(false);
    } catch {setStorageError(true);}
    setDraft(undefined);
    clear();
    setProblem('');
  }
  function edit(chapter:string,group:WorksheetGroup,plan:PhotoPlan,original:PhotoPlan) {
    if (drafts) {
      drafts.update({chapter,output,revision,targetId:group.id,title:group.label+' photos',edits:{},methodCells:[],
        photos:[],missingPhotos:[],liveWord:state.live?.status==='current',photoGroup:{id:group.id,matrix},photoPlan:plan},
        samePlan(plan,original));
      return;
    }
    if (busy || (draft && (draft.id!==group.id || !current))) return;
    if (samePlan(plan,original)) { discard(); return; }
    setProblem('');
    setDraft({id:group.id,matrix,chapter,output,revision,plan});
    try {
      token.current=keepPending(project,{chapter,output,revision,targetId:group.id,title:group.label+' photos',
        edits:{},methodCells:[],photos:[],missingPhotos:[],liveWord:state.live?.status==='current',
        photoGroup:{id:group.id,matrix},photoPlan:plan},token.current);
      setStorageError(false);
    } catch {setStorageError(true);}
  }
  async function save() {
    if (!draft || busy || !canSave) return;
    const backup=readPending(project,output,revision);
    if (backup && backup.token!==token.current) {
      setProblem('Another draft needs review. Check the other report window before saving photos.');
      return;
    }
    const release=beginOperation();
    if (!release) return;
    setBusy(true);
    setProblem('');
    try {
      const next=await saveGroupPhotos(project,output,revision,draft.chapter,matrix,draft.id,draft.plan);
      if (!active.current) return;
      if (next.project_id!==project || next.context.matrix_id!==matrix || next.revision<revision ||
          !next.outputs.length || !next.live) throw new Error('Could not verify this report. Check the current Word file.');
      discard();
      onChanged(next);
      return next;
    } catch (cause) {
      if (active.current) setProblem(cause instanceof Error ? cause.message : 'Check the project report and retry saving photos.');
    } finally {
      release();
      if (active.current) setBusy(false);
    }
  }
  useLayoutEffect(()=>{
    if (!dirty) return;
    const handle={save,discardPending:discard};
    saveRef.current=handle;
    return ()=>{ if (saveRef.current===handle) saveRef.current=null; };
  });
  return {draft,drafts,edit,dirty,discard,canSave,setReady,problem,storageError,busy,save};
}

export type ResultPhotoEditor = {
  photos:ReturnType<typeof useResultPhotos>; state:ReportAuthoringState; chapter:ReportChapter;
  disabled:boolean; product?:string;
};

export function ResultPhotos({editor,group,locked}:{
  editor:ResultPhotoEditor; group:WorksheetGroup; locked:boolean;
}) {
  const {photos,state,chapter,product}=editor;
  const matches=chapter.result_photos?.filter(item=>item.group_id===group.id);
  const current=matches?.length===1 ? matches[0] : undefined;
  const warning=chapter.result_photos_warning || current?.issue;
  const original=current?.photo_plan;
  const {draft,setReady}=photos;
  const pending=photos.drafts?.group(group.id);
  const match=!draft || (draft.chapter===chapter.id && draft.id===group.id && draft.matrix===state.context.matrix_id);
  const disabled=editor.disabled || locked || !match || !!warning || !original;
  useLayoutEffect(()=>{
    setReady(!disabled);
    return ()=>setReady(false);
  },[disabled,setReady]);
  if (!match) return <p role="alert">Return to the group with unsaved photos before editing.</p>;
  if (!original || warning) return <p className="c6-warning" role="status">
    {warning || 'Check this group and its Word heading before adding photos.'}
  </p>;
  return <><SampleGallery key={group.id} resultGroup={group} product={product} projectId={state.project_id}
    outputId={state.outputs.at(-1)!.output_id} samples={[]} sources={state.sources} disabled={disabled}
    plan={pending?.photoPlan ?? draft?.plan ?? original} change={plan=>{ if (!disabled) photos.edit(chapter.id,group,plan,original); }}/>
    {pending && <button type="button" disabled={disabled} className="report-editor-link"
      onClick={()=>{if (window.confirm('Discard the unsaved photo changes in this group?')) photos.drafts?.update(pending,true);}}>
      Discard photos…</button>}</>;
}
