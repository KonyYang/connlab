import type {
  ChapterBlock, ChapterEdit, ChapterPattern, ReportChapter, ReportTableNote, TableDifference, TablePosition,
} from '../../api/reportChapters';
import { typedRange } from './wordingBody';
import type { MethodCell } from './MethodTable';
import type {ReportEdition} from '../../api/reportStepPlan';
import type {ApplyPlan} from './reportStepPlan';
import type {WorksheetIdentity} from '../../api/resultsWorksheet';

export type TableBlock = Extract<ChapterBlock, {kind:'table'}>;
export type TemplateSource = Pick<ChapterPattern, 'source_name'|'source_sha256'>;
export type TableDraft = {
  plan?:{matrix:string;report?:ReportEdition;currentGroup?:string;blocked?:string;applied:ApplyPlan;go:(step:WorksheetIdentity)=>void};
  projectId:string; chapter:ReportChapter; source?:TemplateSource;
  edits:Record<string,ChapterEdit>; cells:MethodCell[];
  change:(edits:Record<string,ChapterEdit>, cells:MethodCell[])=>void;
};

export const sameCell = (a:TablePosition|undefined, b:TablePosition) => a?.row===b.row && a.column===b.column;
export const at = (row:number, column:number) => (position:TablePosition) => sameCell(position,{row,column});

export function updatedText(encoded:string,input:HTMLTextAreaElement) {
  const {start,end,inserted}=typedRange(encoded,input.value,input.selectionStart,false);
  return encoded.slice(0,start)+inserted+encoded.slice(end);
}

export function tableGeometry(block:TableBlock, sequence:boolean) {
  // Word uses physical cell indexes in writes, even where the browser uses spanned columns.
  const spans=block.rows.map((row,r)=>{
    let start=0;
    return row.map((_,c)=>{
      const layout=block.layout[r]?.[c];
      const width=layout?.span || 1;
      const cell={start, width, height:1, merge:layout?.merge};
      start+=width;
      return cell;
    });
  });
  const columns=Math.max(1,...spans.map(row=>row.reduce((sum,s)=>sum+s.width,0)));
  spans.forEach((row,r)=>row.forEach(cell=>{
    if (cell.merge!=='restart') return;
    for (let i=r+1;i<spans.length;i++) {
      const next=spans[i].find(item=>item.start===cell.start);
      if (next?.merge!=='continue' || next.width!==cell.width) break;
      cell.height++;
      next.height=0;
    }
  }));
  const headers=sequence && block.rows.length>1 && (spans[0]?.[0]?.height===2 ||
    (/^test\s+sequence$/i.test(block.rows[0]?.[1]?.trim()) && !block.rows[1][0]?.trim())) ? 2 : 1;
  function label(c:number) {
    const raw=block.rows[headers-1]?.[c]?.trim() || block.rows[0]?.[c]?.trim();
    const marker=linkedNote(block.notes ?? [],{row:headers-1,column:c})?.marker;
    const value=marker && raw?.endsWith(marker) ? raw.slice(0,-marker.length).trimEnd() : raw;
    if (!value) return 'Column '+(c+1);
    return c && sequence && !/^(?:group\b|test\s+sequence$)/i.test(value) ? 'Group '+value : value;
  }
  return {spans, columns, headers, label};
}

export function updateCellRows(rows:string[][], row:number, columns:number[], values:string[]) {
  return rows.map((line,r)=>r===row ? line.map((old,c)=>columns.includes(c) ? values[c] : old) : line);
}

export function updateTable(
  draft:TableDraft, block:TableBlock, changes:Partial<ChapterEdit>, cells=draft.cells,
) {
  const previous=draft.edits[block.id];
  const edit={...previous,...changes,id:block.id};
  const rows=edit.rows ?? block.rows;
  // Acknowledgement is valid only for the exact wording that was reviewed.
  if (edit.keep) {
    edit.keep=edit.keep.filter(({row,column})=>(previous?.rows ?? block.rows)[row][column]===rows[row][column]);
    if (!edit.keep.length) delete edit.keep;
  }
  if (edit.notes && JSON.stringify(edit.notes)===JSON.stringify(block.notes)) delete edit.notes;
  if (changes.figures && JSON.stringify(changes.figures)===JSON.stringify(block.figures)) delete edit.figures;
  const changed=rows.some((values,r)=>values.some((text,c)=>text!==block.rows[r][c]));
  const next={...draft.edits};
  if (!changed && !edit.notes && !edit.keep && !edit.figures) delete next[block.id];
  else next[block.id]={...edit,rows};
  const remaining=cells.filter(cell=>cell.origin.block_id!==block.id || rows[cell.origin.row][cell.column]===cell.value);
  draft.change(next,remaining);
  return {next,remaining};
}

export function availableMarker(rows:string[][], notes:ReportTableNote[]) {
  const taken=new Set(notes.map(n=>n.marker));
  // A historic unpaired prefix is literal text. Do not create a new association
  // with that symbol when a different cell explicitly requests a footnote.
  for (const note of notes) {
    const prefix=note.text.match(/^\s*(\*{1,2}|#{1,2}|\^{1,2})/);
    if (prefix) taken.add(prefix[1]);
  }
  for (const row of rows) for (const value of row) {
    const match=value.match(/[*#^]+\s*$/);
    if (match) taken.add(match[0].trim());
  }
  return ['*','#','^','**','##','^^'].find(marker=>!taken.has(marker));
}

export function linkedNote(notes:ReportTableNote[], position:TablePosition) {
  return notes.find(note=>note.links?.some(at(position.row,position.column)));
}

// Matrix proposals preserve the marker found when the Word file opened. Use the current
// draft's link instead, so accepting a value cannot resurrect a deleted footnote.
export function alignMarker(source:TableDifference, block:TableBlock, notes:ReportTableNote[]) {
  const prior=linkedNote(block.notes ?? [],source)?.marker;
  const active=linkedNote(notes,source)?.marker;
  let proposed=source.proposed;
  if (prior && proposed.endsWith(prior)) proposed=proposed.slice(0,-prior.length);
  if (active) proposed+=active;
  return {...source,proposed};
}

export function removeNoteMarkers(
  note:ReportTableNote, rows:string[][], block:TableBlock, notes:ReportTableNote[],
):string[][] | null {
  if (!note.links?.length) return rows;
  const marker=note.marker;
  if (!marker || notes.some(other=>other.id!==note.id && other.marker===marker)) return null;
  const next=rows.map(line=>line.slice());
  for (const {row,column} of note.links) {
    const value=next[row]?.[column];
    if (!block.editable_cells[row]?.[column] || value?.match(/[*#^]+(?=\s*$)/)?.[0]!==marker) return null;
    next[row][column]=value.replace(/[*#^]+(?=\s*$)/,'');
  }
  return next;
}
