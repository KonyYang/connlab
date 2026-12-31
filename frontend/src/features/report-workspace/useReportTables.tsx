import {useLayoutEffect, useRef, useState} from 'react';
import {saveReportTables, type ChapterEdit, type ReportChapter} from '../../api/reportChapters';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import {methodSources, type MethodCell} from './MethodTable';
import {MethodFigures} from './MethodFigures';
import {ReportTablesEditor} from './ReportTablesEditor';
import {updateTable, type TableDraft} from './reportTables';

import {emptyDraft,type ReportDrafts} from './reportDrafts';
type Entry = {edits:Record<string,ChapterEdit>; cells:MethodCell[]};
type Draft = {output:string; revision:number; project:string; entries:Record<string,Entry>};
type Options = {
  drafts?:ReportDrafts; projectId:string; state:ReportAuthoringState; disabled:boolean;
  beginOperation:()=> (()=>void)|null; onChanged:(next:ReportAuthoringState)=>void;
};

export function tableChapter(item:ReportChapter) {
  return (item.number===4 || item.number===5) && item.blocks.some(b=>b.kind==='table');
}

export function showMatrixComparison(item:ReportChapter) {
  return (item.number===4 || item.number===5) && (!tableChapter(item) || !!item.table_notice ||
    item.blocks.some(b=>b.kind==='table' && b.differences?.some(d=>d.protected || d.impact)));
}

// The workspace keeps ownership of the draft even while a different chapter is mounted.
// Only explicit Save (or draft preview/create) may advance the current Word output.
export function useReportTables({projectId,state,drafts,disabled,beginOperation,onChanged}:Options) {
  const current=state.outputs.at(-1)!;
  const [draft,setDraft]=useState<Draft>();
  const [error,setError]=useState('');
  const saving=useRef(false);
  const active=useRef(true);
  useLayoutEffect(()=>{active.current=true;return ()=>{active.current=false;};},[]);
  const stale=draft && (draft.output!==current.output_id || draft.revision!==state.revision || draft.project!==projectId);

  function discard() {
    setDraft(undefined);
    setError('');
  }
  function changes() {
    return Object.entries(draft?.entries ?? {}).map(([chapter_id,{edits,cells}])=>({
      chapter_id, edits:Object.values(edits), method_sources:methodSources(cells,edits),
    }));
  }
  async function save() {
    if (!draft || disabled || stale || saving.current) return;
    const release=beginOperation();
    if (!release) return;
    saving.current=true;
    setError('');
    try {
      const next=await saveReportTables(projectId,draft.output,draft.revision,changes());
      if (active.current) {
        discard();
        onChanged(next);
      }
      return next;
    } catch (cause) {
      if (active.current) setError(cause instanceof Error ? cause.message : 'Could not save the report tables.');
    } finally {
      saving.current=false;
      release();
    }
  }
  function render(chapter:ReportChapter,locked:boolean,plan?:TableDraft['plan']) {
    const shared=drafts?.chapter(chapter.id);
    const entry=shared?.table ? {edits:shared.edits,cells:shared.methodCells} : !stale && draft?.entries[chapter.id];
    const model:TableDraft={
      plan,
      projectId,chapter,source:{source_name:current.file_name,source_sha256:current.artifact?.sha256 || ''},
      edits:entry ? entry.edits : {},cells:entry ? entry.cells : [],
      change(edits,cells) {
        if (locked || stale || saving.current) return;
        setError('');
        if (drafts) {
          drafts.update({...emptyDraft(state,chapter),table:true,edits,methodCells:cells},!Object.keys(edits).length);
          return;
        }
        setDraft(old=>{
          const entries={...old?.entries};
          if (Object.keys(edits).length) entries[chapter.id]={edits,cells};
          else delete entries[chapter.id];
          return Object.keys(entries).length ? {project:projectId,output:current.output_id,revision:state.revision,entries} : undefined;
        });
      },
    };
    return <section className="report-word-chapter" key={chapter.id}><ReportTablesEditor {...model} disabled={locked || stale}
      figures={block=>block.figures && <MethodFigures block={block}
        figures={model.edits[block.id]?.figures ?? block.figures}
        onChange={figures=>updateTable(model,block,{figures})}/>}/></section>;
  }
  return {dirty:!!draft,stale,save,discard,render,changes,draft,error:stale ?
    'The report changed outside this draft. Review the current file before discarding your changes.' : error};
}
