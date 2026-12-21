import { useState, type ReactNode } from 'react';
import type { ChapterEdit, ReportTableNote, TablePosition } from '../../api/reportChapters';
import { displayText } from './wordingBody';
import { ReportTableText, ReportTablesGrid } from './ReportTablesGrid';
import { TableNotes } from './TableNotes';
import { availableMarker, linkedNote, removeNoteMarkers, tableGeometry, updateCellRows, updateTable,
  type TableBlock, type TableDraft } from './reportTables';
import './reportTables.css';

type Props = TableDraft & {disabled?:boolean; figures?:(block:TableBlock)=>ReactNode};
type Undo = {block:TableBlock; before?:ChapterEdit; after?:ChapterEdit; cells:TableDraft['cells']};
function ReportTable({draft,block,index,figures}:{
  draft:TableDraft; block:TableBlock; index:number; figures?:ReactNode;
}) {
  const edit=draft.edits[block.id];
  const rows=edit?.rows ?? block.rows;
  const notes=edit?.notes ?? block.notes ?? [];
  const sequence=draft.chapter.number===4;
  const geometry=tableGeometry(block,sequence);
  const [active,select]=useState<TablePosition>();
  const [noteId,focusNote]=useState<string>();
  const [undo,setUndo]=useState<Undo>();
  const highlighted=notes.find(note=>note.id===noteId);
  // Only an actual group label may take a header footnote. Single-group tables
  // sometimes have a plain "Test Sequence" heading with no group row.
  const groupHeader=active && active.row===geometry.headers-1 &&
    geometry.spans[active.row][active.column].width===1 && geometry.spans[active.row][active.column].height===1 &&
    /^(?:group\s*#?\s*)?(?:\d+[a-z]*|[a-z]{1,3}\d*)[*#^]{0,2}$/i.test(rows[active.row][active.column].trim());
  const link=sequence && active && (active.row>=geometry.headers || groupHeader) && active.column>0 ? active : undefined;
  const existing=link && linkedNote(notes,link);
  const marker=availableMarker(rows,notes);
  const canLink=link && marker && !existing && block.editable && block.editable_cells[link.row]?.[link.column] &&
    /[\p{L}\p{N}]\s*$/u.test(rows[link.row][link.column]);

  function commit(next:ReportTableNote[]) {
    // Only an explicit link operation owns a cell marker. Free text never changes rows.
    const added=next.find(note=>note.links?.length && !notes.some(item=>item.id===note.id));
    const removed=notes.find(note=>note.links?.length && !next.some(item=>item.id===note.id));
    let values=removed ? removeNoteMarkers(removed,rows,block,notes) : rows;
    if (!values) return;
    if (added?.marker) {
      for (const {row,column} of added.links ?? []) {
        const line=values[row].slice();
        const original=block.rows[row][column];
        // Retyping a cleared historical footnote must preserve spaces after the marker.
        const suffix=original.match(/([*#^]+)(\s*)$/);
        line[column]=suffix?.[1]===added.marker && original.replace(/[*#^]+(?=\s*$)/,'')===line[column]
          ? original : line[column]+added.marker;
        values=updateCellRows(values,row,[column],line);
      }
    }
    const {next:updated}=updateTable(draft,block,{rows:values,notes:next});
    setUndo(added || removed ? {block,before:edit,after:updated[block.id],cells:draft.cells} : undefined);
  }
  function restore(snapshot:Undo) {
    const next={...draft.edits};
    if (snapshot.before) next[block.id]=snapshot.before;
    else delete next[block.id];
    const others=draft.cells.filter(cell=>cell.origin.block_id!==block.id);
    draft.change(next,[...others,...snapshot.cells.filter(cell=>cell.origin.block_id===block.id)]);
    setUndo(undefined);focusNote(undefined);
  }
  return <section className="rt-block">
    <ReportTablesGrid {...{draft,block,rows,notes,index,active,highlighted}}
      choose={position=>{select(position);focusNote(undefined);}}/>
    {block.notes && <TableNotes projectId={draft.projectId} chapter={draft.chapter} source={draft.source}
      label={'Table '+index+' notes'} notes={notes} onChange={commit} footnotes={{
        active:noteId,focus:id=>{select(undefined);focusNote(id);},label:geometry.label,
        target:canLink && link && marker ? {position:link,marker} : undefined,existing,
        removable:note=>!!removeNoteMarkers(note,rows,block,notes),
        undo:undo && undo.block===block && undo.after===edit ? ()=>restore(undo) : undefined,
      }}/>}
    {figures && <div className="rt-below">{figures}</div>}
  </section>;
}

export function ReportTablesEditor({figures,disabled,...draft}:Props) {
  const {chapter,edits,cells,change}=draft;
  const tables=chapter.blocks.filter((item):item is TableBlock=>item.kind==='table');
  const covered=new Set(tables.flatMap(table=>[
    ...(table.notes ?? []).map(note=>note.id), ...(table.figures ?? []).map(figure=>figure.id),
  ]));
  // Hide only paragraphs owned by an original table. A draft deletion must not reveal their stale text.
  return <fieldset className="rt-editor" disabled={disabled}>
    {chapter.table_notice && <div role="alert">{chapter.table_notice}</div>}
    {chapter.blocks.map(block=>{
      if (block.kind==='table') return <ReportTable key={block.id} draft={draft} block={block}
        index={tables.indexOf(block)+1} figures={block.figures && figures?.(block)}/>;
      if (covered.has(block.id) || block.layout_spacer) return null;
      if (!block.editable) return <div key={block.id} className="rt-paragraph">{displayText(block.text)}</div>;
      return <div key={block.id} className="rt-paragraph">
        <ReportTableText label="Report paragraph" value={edits[block.id]?.text ?? block.text} change={text=>{
          const next={...edits};
          if (text===block.text) delete next[block.id];
          else next[block.id]={id:block.id,text};
          change(next,cells);
        }}/>
      </div>;
    })}
  </fieldset>;
}
