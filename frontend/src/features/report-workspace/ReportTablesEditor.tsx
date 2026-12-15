import { useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import type { ChapterEdit, ReportTableNote, TablePosition } from '../../api/reportChapters';
import { ActionButton, IconButton } from '../../components/common/Actions';
import { displayText } from './wordingBody';
import { ReportTableText, ReportTablesGrid } from './ReportTablesGrid';
import { ReportTablesNoteTemplate } from './ReportTablesNoteTemplate';
import { availableMarker, linkedNote, removeNoteMarkers, tableGeometry, updateCellRows, updateTable,
  type TableBlock, type TableDraft } from './reportTables';
import './reportTables.css';

type Props = TableDraft & {disabled?:boolean; figures?:(block:TableBlock)=>ReactNode};
type NoteActions = {
  choose:()=>void; leave:()=>void; edit:(text:string,pattern?:string,replace?:boolean)=>void;
  remove?:()=>void;
};

function Note({draft,note,linked,focused,choose,leave,edit,remove}:NoteActions & {
  draft:TableDraft; note:ReportTableNote; linked:string; focused:boolean;
}) {
  const [dialog,open]=useState<{trigger:HTMLElement;save:boolean}>();
  const label=linked ? 'Note for '+linked : 'Note';
  const field=useRef<HTMLDivElement>(null);
  useLayoutEffect(()=>{
    if (focused && !field.current?.contains(document.activeElement)) field.current?.querySelector('textarea')?.focus();
  },[focused]);
  return <div className="rt-note">
    <div className="rt-note-field" ref={field}>
      {(linked || note.marker) && <strong>{linked} {note.marker}</strong>}
      {note.editable ? <ReportTableText label={label} value={note.text} placeholder="Add a note…"
        change={text=>edit(text,note.pattern_id)} focus={choose} leave={leave}/>
        : <span title="Protected Word content">{displayText(note.text)}</span>}
    </div>
    {focused && note.editable && <div className="rt-controls">
      <ActionButton icon="library" variant="quiet" size="compact"
        onClick={event=>open({save:false,trigger:event.currentTarget})}>Use template</ActionButton>
      <ActionButton icon="save" size="compact" disabled={!note.text.trim()}
        onClick={event=>open({save:true,trigger:event.currentTarget})}>Save as template</ActionButton>
      {remove && <IconButton icon="trash" label="Delete note" variant="risk" onClick={remove}/>}
    </div>}
    {dialog && <ReportTablesNoteTemplate draft={draft} text={note.text} {...dialog} close={()=>open(undefined)}
      use={(value,id)=>{open(undefined);edit(value,id,true);}}/>}
  </div>;
}

type Undo = {before?:ChapterEdit; after?:ChapterEdit; cells:TableDraft['cells']};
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

  function commit(next:ReportTableNote[],values=rows,reversible=false) {
    const {next:updated}=updateTable(draft,block,{rows:values,notes:next});
    setUndo(reversible ? {before:edit, after:updated[block.id], cells:draft.cells} : undefined);
  }
  function add(position?:TablePosition) {
    const note:ReportTableNote={id:'local-'+crypto.randomUUID(),text:'',editable:true};
    let values=rows;
    if (position && marker) {
      note.marker=marker;note.links=[position];
      const {row,column}=position;
      const line=rows[row].slice();
      line[column]+=marker;
      values=updateCellRows(rows,row,[column],line);
    }
    select(undefined);focusNote(note.id);
    commit([...notes,note],values);
  }
  function restore(snapshot:Undo) {
    const next={...draft.edits};
    if (snapshot.before) next[block.id]=snapshot.before;
    else delete next[block.id];
    const others=draft.cells.filter(cell=>cell.origin.block_id!==block.id);
    draft.change(next,[...others,...snapshot.cells.filter(cell=>cell.origin.block_id===block.id)]);
    setUndo(undefined);focusNote(undefined);
  }
  function renderNote(note:ReportTableNote) {
    const linked=[...new Set(note.links?.map(({column})=>geometry.label(column)))].join(', ');
    const withoutMarkers=removeNoteMarkers(note,rows,block,notes);
    return <Note key={note.id} draft={draft} note={note} linked={linked} focused={noteId===note.id}
      choose={()=>{select(undefined);focusNote(note.id);}} leave={()=>focusNote(undefined)}
      edit={(text,pattern_id,replace)=>commit(notes.map(item=>item===note ? {...item,text,pattern_id} : item),rows,replace)}
      remove={withoutMarkers ? ()=>{
        focusNote(undefined);
        commit(notes.filter(item=>item!==note),withoutMarkers,true);
      } : undefined}/>;
  }
  return <section className="rt-block">
    <ReportTablesGrid {...{draft,block,rows,notes,index,active,highlighted}}
      choose={position=>{select(position);focusNote(undefined);}}/>
    {notes.map(renderNote)}
    <div className="rt-below">
      {block.notes && <ActionButton icon="plus" variant="quiet" size="compact"
        onClick={()=>add()}>Add note</ActionButton>}
      {block.notes && canLink && <ActionButton icon="plus" variant="quiet" size="compact"
        onClick={()=>add(link)}>Add note for {geometry.label(link.column)}</ActionButton>}
      {existing?.editable && <ActionButton icon="edit" variant="quiet" size="compact"
        onClick={()=>{select(undefined);focusNote(existing.id);}}>Edit note {existing.marker}</ActionButton>}
      {undo && undo.after===edit && <ActionButton icon="undo" variant="quiet" size="compact"
        onClick={()=>restore(undo)}>Undo</ActionButton>}
      {figures}
    </div>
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
