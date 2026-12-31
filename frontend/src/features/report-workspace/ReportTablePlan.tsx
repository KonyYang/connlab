import {useState} from 'react';
import type {TablePosition} from '../../api/reportChapters';
import type {StepFields} from '../../api/reportStepPlan';
import {ReportPlanEditor} from './ReportPlanEditor';
import {type PlanOrigin} from './reportStepPlan';
import {linkedNote,tableGeometry,updateCellRows,updateTable,type TableBlock,type TableDraft} from './reportTables';

type Prompt={position:TablePosition;anchor:HTMLElement};
const methodKeys=['test','method','condition','requirement'] as const;
export function useTablePlan(draft:TableDraft,block:TableBlock,rows:string[][]) {
  const [prompt,request]=useState<Prompt>();
  const link=draft.plan;
  if (!link) return {};
  const sequence=draft.chapter.number===4;
  function edit(position:TablePosition,anchor:HTMLElement) {
    request({position,anchor});
  }
  if (!prompt) return {edit};
  const {anchor,position:{row,column}}=prompt;
  const geometry=tableGeometry(block,sequence);
  const original=block.rows[row];
  const values=rows[row];
  const edited=values.flatMap((value,c)=>value!==original[c]?[c]:[]);
  const cellValue=(text:string,c:number)=>{
    const marker=linkedNote(block.notes ?? [],{row,column:c})?.marker;
    return marker && text.trimEnd().endsWith(marker)?text.trimEnd().slice(0,-marker.length).trimEnd():text;
  };
  const typed:Partial<StepFields>={};
  if (!sequence) for(const c of edited) typed[methodKeys[c]]=cellValue(values[c],c);
  const basis={matrix_id:draft.chapter.matrix_id,revision:draft.chapter.matrix_revision};
  const origin:PlanOrigin=sequence?{
    ...basis,kind:'sequence',label:geometry.label(column),test:cellValue(original[0],0),
    index:row-geometry.headers,original:cellValue(original[column],column),
    ...(edited.includes(column) && {typed:cellValue(values[column],column)}),
  }:{...basis,kind:'method',row:original,index:row-geometry.headers,currentGroup:link.currentGroup,typed};
  const entry=draft.edits[block.id];
  // Consume only this explicit technical change. A separate chapter draft,
  // a linked note or another edited cell must never move to a different row.
  const unrelated=Object.keys(draft.edits).some(id=>id!==block.id) || !!entry && (!!entry.notes ||
    !!entry.figures || !!entry.keep?.length || rows.some((line,i)=>line.some((text,c)=>
      text!==block.rows[i][c] && (i!==row || sequence && c!==column))));
  const blocked=link.blocked || (unrelated?'Save the other table changes first. Your current input is retained.':undefined);
  const close=()=>request(undefined);
  return {edit,editor:<ReportPlanEditor {...{anchor,origin,blocked,close}} project={draft.projectId}
    matrix={link.matrix} report={link.report} go={step=>{close();link.go(step);}}
    applied={(next,report)=>{
      if (edited.length) updateTable(draft,block,{rows:updateCellRows(rows,row,edited,original)});
      close();
      link.applied(next,report);
    }}/>};
}
