import type {ReportChapter} from '../../api/reportChapters';
import {emptyDraft,notesKey,type ReportDrafts} from './reportDrafts';
import {TableNotes} from './TableNotes';

type Props = {
  drafts?:ReportDrafts;
  chapter:ReportChapter;
  group?:string;
  caption?:string;
  disabled:boolean;
};

export function ReportNotes({drafts,chapter,group,caption,disabled}:Props) {
  if (!drafts) return null;
  const matches=chapter.result_photos?.filter(g=>g.group_id===group);
  const area=group===undefined?chapter:matches?.length===1?matches[0]:undefined;
  if (area?.notes_issue) return <small role="status">{area.notes_issue}</small>;
  const original=area?.report_notes;
  if (!original) return null;
  const {state}=drafts;
  const output=state.outputs.at(-1)!;
  const key=notesKey(chapter.id,group);
  const entry=drafts.entries[key];
  return <TableNotes key={key} disabled={disabled} projectId={state.project_id} chapter={chapter}
    caption={caption} label={(caption || chapter.title)+' notes'}
    source={{source_name:output.file_name,source_sha256:output.artifact?.sha256 || ''}}
    notes={entry?.notes?.items ?? original} onChange={items=>{
      const unchanged=items.length===original.length && items.every((item,index)=>
        item.id===original[index].id && item.text===original[index].text);
      drafts.update({...emptyDraft(state,chapter),notes:{items,group_id:group,
        matrix_id:group?state.context.matrix_id ?? undefined:undefined}},unchanged);
    }}/>
}
