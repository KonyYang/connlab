import { useLayoutEffect, useRef, useState } from 'react';
import type { ReportTableNote, TablePosition } from '../../api/reportChapters';
import { ActionButton, IconButton } from '../../components/common/Actions';
import { UiIcon } from '../../components/common/UiIcon';
import { ReportTableText } from './ReportTablesGrid';
import { ReportTablesNoteTemplate, type NoteTemplateContext } from './ReportTablesNoteTemplate';
import { displayText } from './wordingBody';
import './reportTables.css';

type Footnotes = {
  label:(column:number)=>string;
  target?:{position:TablePosition; marker:string};
  existing?:ReportTableNote;
  removable:(note:ReportTableNote)=>boolean;
  active?:string; focus:(id?:string)=>void;
  undo?:()=>void;
};
export type TableNotesProps = NoteTemplateContext & {
  notes:ReportTableNote[]; onChange:(next:ReportTableNote[])=>void;
  disabled?:boolean; label?:string; caption?:string; footnotes?:Footnotes;
};
type Placeholder = {note:ReportTableNote; index:number; basis:string; added:boolean};
type Undo = {before:ReportTableNote[]; after:string; typing?:string};
type Dialog = {trigger:HTMLElement; save:boolean; note?:ReportTableNote; basis:string};

function newNote():ReportTableNote {
  return {id:'local-'+crypto.randomUUID(),text:'',editable:true};
}

const linkIds=(notes:ReportTableNote[])=>JSON.stringify(notes.filter(note=>note.links?.length).map(note=>note.id).sort());

function replaceNote(notes:ReportTableNote[],note:ReportTableNote,pending?:Placeholder) {
  const index=notes.findIndex(item=>item.id===note.id);
  const next=notes.slice();
  if (index>=0) next[index]=note;
  else if (pending?.note.id===note.id) next.splice(pending.index,0,note);
  else next.push(note);
  return next;
}

function NoteField({note,label,linked,focus,choose,change,leave}:{
  note:ReportTableNote; label:string; linked?:string; focus:boolean;
  choose:()=>void; change:(text:string)=>void; leave:()=>void;
}) {
  const field=useRef<HTMLDivElement>(null);
  useLayoutEffect(()=>{
    if (focus && !field.current?.contains(document.activeElement)) field.current?.querySelector('textarea')?.focus();
  },[focus]);
  return <div className="rt-note-field" ref={field}>
    {(linked || note.marker) && <strong>{linked} {note.marker}</strong>}
    {note.editable ? <ReportTableText label={linked ? 'Note for '+linked : label} value={note.text}
      placeholder="Write or paste a note…" rows={2} change={change} focus={choose} leave={leave}/>
      : <><span title="Protected Word content"><UiIcon name="lock"/></span><span>{displayText(note.text)}</span></>}
  </div>;
}

export function TableNotes({notes,onChange,disabled,label,caption,footnotes,...context}:TableNotesProps) {
  const [selected,select]=useState<string>();
  const [blank,setBlank]=useState<Placeholder>();
  const [undo,setUndo]=useState<Undo>();
  const [dialog,open]=useState<Dialog>();
  const blankField=useRef<HTMLDivElement>(null);
  const active=footnotes ? footnotes.active : selected;
  const focus=footnotes?.focus ?? select;
  const {projectId,chapter,source}=context;
  const scope=JSON.stringify([projectId,chapter.number,label,source?.source_sha256]);
  const basis=scope+JSON.stringify(notes);
  // A blank textarea has no corresponding Word paragraph. Retain it while the
  // engineer types so clearing or replacing a note never submits an empty item.
  const pending=blank?.basis===basis && (!blank.note.links?.length || blank.note.id===active) ? blank : undefined;
  const visible=notes.slice();
  if (pending) visible.splice(pending.index,0,pending.note);

  function commit(next:ReportTableNote[],typing?:string) {
    const before=typing && undo?.typing===typing && undo.after===basis ? undo.before : notes;
    const after=scope+JSON.stringify(next);
    // A changed link also updates table cells. Only the table owner can restore
    // those changes together, and only while its exact row snapshot still applies.
    setUndo(linkIds(notes)!==linkIds(next) || scope+JSON.stringify(before)===after ? undefined : {before,after,typing});
    setBlank(undefined);
    onChange(next);
  }
  function add(target?:Footnotes['target']) {
    if (pending?.added) {
      blankField.current?.querySelector('textarea')?.focus();
      return;
    }
    const note=newNote();
    if (target) {note.marker=target.marker;note.links=[target.position];}
    setBlank({note,index:notes.length,basis,added:true});
    focus(note.id);
  }
  function update(note:ReportTableNote, text:string) {
    const next={...note,text:displayText(text)};
    if (text.trim()) {
      commit(replaceNote(notes,next,pending),note.id);
      return;
    }
    if (note!==pending?.note && note.links?.length && !footnotes?.removable(note)) return;
    const index=note===pending?.note ? pending.index : notes.indexOf(note);
    const kept=notes.filter(item=>item.id!==note.id);
    if (kept.length!==notes.length) commit(kept);
    setBlank({note:next,index,basis:scope+JSON.stringify(kept),added:!!pending?.added && note===pending.note});
  }
  function remove(note:ReportTableNote) {
    focus(undefined);
    if (note===pending?.note) setBlank(undefined);
    else commit(notes.filter(item=>item!==note));
  }
  function move(note:ReportTableNote,by:number) {
    const index=notes.indexOf(note);
    const next=notes.slice();
    next.splice(index,1);
    next.splice(index+by,0,note);
    commit(next);
    focus(note.id);
  }
  function restore() {
    setBlank(undefined);focus(undefined);
    if (pending?.added) return;
    setUndo(undefined);
    if (footnotes?.undo) footnotes.undo();
    else if (undo?.after===basis) onChange(undo.before);
  }
  function use(text:string,pattern_id?:string) {
    if (!dialog || dialog.basis!==basis || disabled) return;
    const target=dialog.note ?? pending?.note;
    const changed={...(target ?? newNote()),text:displayText(text),pattern_id};
    commit(replaceNote(notes,changed,pending));
    open(undefined);
    focus(changed.id);
  }
  function renderNote(note:ReportTableNote,index:number) {
    const focused=note.id===active;
    const linked=[...new Set(note.links?.map(({column})=>footnotes?.label(column)))].join(', ');
    const removable=note===pending?.note || !note.links?.length || footnotes?.removable(note);
    const number=index+1;
    return <div className="rt-note" key={note.id} ref={note===pending?.note ? blankField : undefined}>
      <NoteField note={note} label={visible.length===1 ? 'Note' : 'Note '+number} linked={linked}
        focus={focused} choose={()=>focus(note.id)} leave={()=>focus(undefined)}
        change={text=>update(note,text)}/>
      {note.editable && <div className="rt-controls">
        {focused && <>
          <IconButton icon="library" label="Use template" variant="quiet"
            onClick={event=>open({trigger:event.currentTarget,save:false,note,basis})}/>
          <IconButton icon="save" label="Save as template" variant="quiet" disabled={!note.text.trim()}
            onClick={event=>open({trigger:event.currentTarget,save:true,note,basis})}/>
        </>}
        {visible.length>1 && <>
          <IconButton icon="arrow-up" label={'Move note '+number+' up'} variant="quiet"
            disabled={!!pending || !visible[index-1]?.editable} onClick={()=>move(note,-1)}/>
          <IconButton icon="arrow-down" label={'Move note '+number+' down'} variant="quiet"
            disabled={!!pending || !visible[index+1]?.editable} onClick={()=>move(note,1)}/>
        </>}
        {removable && <IconButton icon="trash" label={focused ? 'Delete note' : 'Delete note '+number}
          variant="risk" onClick={()=>remove(note)}/>}
      </div>}
      {focused && !removable && <small>Protected link. Replace the text without clearing the footnote.</small>}
    </div>;
  }
  const {target,existing}=footnotes ?? {};
  return <fieldset className="rt-notes" disabled={disabled} aria-label={label ?? 'Table notes'}
    onBlur={()=>{if (undo?.typing) setUndo({...undo,typing:undefined});}}>
    {visible.map(renderNote)}
    <div className="rt-controls">
      {caption && <strong>{caption}</strong>}
      <ActionButton icon="plus" variant="quiet" size="compact"
        onClick={()=>add()}>Add note</ActionButton>
      {!!visible.length && <ActionButton icon="templates" variant="quiet" size="compact"
        onClick={event=>open({trigger:event.currentTarget,save:false,basis})}>Note templates</ActionButton>}
      {target && !pending && <ActionButton icon="plus" variant="quiet" size="compact"
        onClick={()=>add(target)}>Add note for {footnotes?.label(target.position.column)}</ActionButton>}
      {existing?.editable && <ActionButton icon="edit" variant="quiet" size="compact"
        onClick={()=>focus(existing.id)}>Edit note {existing.marker}</ActionButton>}
      {(pending?.added || footnotes?.undo || undo?.after===basis) && <ActionButton icon="undo" variant="quiet" size="compact"
        onClick={restore}>Undo</ActionButton>}
    </div>
    {dialog?.basis===basis && !disabled && <ReportTablesNoteTemplate draft={context} trigger={dialog.trigger}
      save={dialog.save} text={dialog.note?.text ?? ''} close={()=>open(undefined)} use={use}/>}
  </fieldset>;
}
