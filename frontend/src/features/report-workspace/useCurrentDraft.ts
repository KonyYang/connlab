import {useContext,useEffect,useLayoutEffect,useRef,useState,type RefObject} from 'react';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import {PreviewContext} from './previewInputs';
import type {ReportDrafts} from './reportDrafts';
import type {useReportSave} from './useReportSave';
import {hasPendingGeneration,type CurrentOutput} from './InternalReportDialog';
import {backgroundTarget} from './chapterTyping';

type Options={
  independentText?:string;
  state:ReportAuthoringState; saving:ReturnType<typeof useReportSave>; drafts:ReportDrafts;
  saveButton:RefObject<HTMLButtonElement|null>; active:boolean; blocked:boolean;
  dirty:boolean; equipment?:string|null; headerPending:boolean; generating:boolean;
  generate:(trigger:HTMLButtonElement,content?:CurrentOutput)=>void;
};

// Worksheet text already has a durable row queue. Only the other chapters
// need a debounced project save. All explicit actions use the same receipt
// and the editor's current worksheet reader (including an unblurred cell).
export function useCurrentDraft(options:Options) {
  const {state,active,blocked,dirty,saving,drafts,equipment,saveButton,generating}=options;
  const channels=useContext(PreviewContext);
  useLayoutEffect(()=>{
    if (!channels || !active || !options.independentText || saving.worksheetEdited || saving.checkReceipt || saving.rereadRequired) return;
    channels.independentText=true;
    return ()=>{delete channels.independentText;};
  },[channels,active,options.independentText,saving.worksheetEdited,saving.checkReceipt,saving.rereadRequired]);
  const current=useRef(options);
  const alive=useRef(true);
  const [preparing,setPreparing]=useState(false);
  const [queued,queue]=useState<HTMLButtonElement>();
  const [blur,settle]=useState(0);
  const preparingNow=useRef(false);
  const [issue,setIssue]=useState('');
  const lastAttempt=useRef<{entries:ReportDrafts['entries'];equipment?:string|null}>(undefined);
  const {entries}=drafts;
  useLayoutEffect(()=>{current.current=options;});
  useLayoutEffect(()=>{alive.current=true;return ()=>{alive.current=false;};},[]);
  const paused=!active || blocked || !dirty || saving.busy || generating || preparing || !!queued || !!saving.error ||
    !!drafts.problem || !!drafts.stale || saving.currentReceipt;
  useEffect(()=>{
    if (paused || (lastAttempt.current?.entries===entries && lastAttempt.current.equipment===equipment)) return;
    const root=saveButton.current?.closest('.report-editor');
    const settled=()=>settle(value=>value+1);
    root?.addEventListener('focusout',settled);
    const timer=window.setTimeout(()=>{
      const trigger=saveButton.current;
      if (!trigger || trigger.disabled || preparingNow.current || drafts.entries!==entries ||
          document.querySelector('[aria-modal="true"],dialog[open]') || hasPendingGeneration(state.project_id)) return;
      const target=backgroundTarget(drafts,root ?? null);
      if (!target) return;
      lastAttempt.current={entries,equipment};
      void current.current.saving.save(trigger,false,target).finally(()=>{
        if (target!=='idle') target.release();
      });
    },1400);
    return ()=>{
      window.clearTimeout(timer);
      root?.removeEventListener('focusout',settled);
    };
  },[paused,entries,equipment,saveButton,drafts,state.project_id,blur]);

  // Structured reports read the durable row drafts directly. A full chapter
  // install for a cell-only keystroke would tear down the active textarea.
  function persistCells() {
    if (!active || dirty || !state.live?.structured_content) return false;
    if (blocked || saving.busy || saving.error || preparing || generating || drafts.stale || drafts.problem) return true;
    const persist=channels?.worksheet?.().persistCells;
    if (!persist) return false;
    try { persist(); }
    catch { setIssue('Finish editing the current result and try again.'); }
    return true;
  }
  async function output(trigger:HTMLButtonElement) {
    if (saving.automatic && !queued) {
      queue(trigger);
      return;
    }
    if (preparingNow.current || generating || !active || blocked || saving.busy) return;
    setIssue('');
    if (hasPendingGeneration(state.project_id)) {
      options.generate(trigger);
      return;
    }
    preparingNow.current=true;
    setPreparing(true);
    try {
      let revision=state.revision;
      const reader=channels?.worksheet?.();
      let versions=reader?.versions;
      // A retained parent cell cannot represent its execution details. Generate
      // from the acknowledged rows, just as preview does, without rewriting it.
      const chapterChanges=dirty || options.headerPending;
      if (reader?.outputFromRows && !chapterChanges && state.live?.structured_content) {
        try {
          await reader.flush?.(new AbortController().signal);
        } catch (error) {
          if (alive.current) setIssue(error instanceof Error?error.message:'Check the unsaved results in Chapter 6.');
          return;
        }
        if (!alive.current) return;
        const latest=channels?.worksheet?.();
        if (!latest?.outputFromRows || !latest.versions || latest.pending?.length || latest.flush ||
            current.current.dirty || current.current.headerPending || current.current.state.revision!==revision) {
          setIssue('Check the current edits in Chapter 6. No file was generated.');
          return;
        }
        versions=latest.versions;
      } else if (chapterChanges || saving.worksheetEdited || reader?.flush || reader?.pending?.length) {
        const installed=await saving.save(trigger);
        if (!installed || !alive.current) return;
        const {next,verified,request}=installed;
        if (verified.excluded.some(row=>row.kind!=='worksheet') || (drafts.next??drafts).dirty) {
          setIssue('Some edits could not be applied. Review them before generating the report.');
          return;
        }
        if (request.worksheet.length) {
          setIssue('Check the unsaved results in Chapter 6. No file was generated.');
          return;
        }
        revision=next.revision;
        versions=request.worksheet_versions;
      }
      options.generate(trigger,{current_content:true,expected_revision:revision,worksheet_versions:versions});
    } finally {
      preparingNow.current=false;
      if (alive.current)setPreparing(false);
    }
  }
  useEffect(()=>{if (!dirty && !saving.worksheetEdited) setIssue('');},[dirty,saving.worksheetEdited]);
  useEffect(()=>{
    if (!queued || saving.busy) return;
    if (!active || saving.error || saving.needsReview || drafts.problem || drafts.stale || !queued.isConnected) {
      queue(undefined);
      return;
    }
    if (blocked) return;
    queue(undefined);
    void output(queued);
  });
  return {output,persistCells,preparing:preparing || !!queued,issue};
}
