import {groupPhotoForm,type ReportAuthoringState} from '../../api/reportAuthoring';
import type {ReportChapter} from '../../api/reportChapters';
import {previewPhotos,type PreviewAction,type PreviewChapter} from '../../api/reportPreview';
import {retainedEquipmentPreview} from './ReportEquipmentEditor';
import type {PendingChapter} from './pendingChapter';
import type {ScopeReader} from './previewInputs';
import type {useResultPhotos} from './ResultPhotos';
import type {useReportTables} from './useReportTables';

type Editor = {
  state:ReportAuthoringState; chapter?:ReportChapter; header?:ReportChapter; held?:PendingChapter;
  photos:ReturnType<typeof useResultPhotos>; tables:ReturnType<typeof useReportTables>;
  worksheetAction:boolean; chapterAction:boolean; chapterDirty:boolean; revisionEditing:boolean;
  worksheetReview:()=>string|undefined; disabledReason?:string;
};

function heldWording(held:PendingChapter):PreviewChapter {
  return {kind:'chapter',request:{expected_revision:held.revision,chapter_id:held.chapter,
    edits:Object.values(held.edits),draft_scope:held.scope?.length ? {scope:held.scope,details:held.details} : undefined}};
}

// Use the same branch order and disabled flags as the footer. The chapter-local
// Equipment and Revision actions are never part of Create report or Save report.
export function editorPreviewScope(editor:Editor):ScopeReader {
  const {state,chapter,header,held,photos,tables,worksheetAction,chapterAction,chapterDirty,revisionEditing,
    worksheetReview,disabledReason}=editor;
  const expected_revision=state.revision;
  return (mode,sheet)=>{
    const working=mode==='working';
    let action:PreviewAction='none';
    let reason=disabledReason;
    if (!reason) {
      if (photos.dirty) action='photos';
      else if (worksheetAction) {
        if (sheet?.token) action='worksheet';
        else reason=sheet?.blocked || 'Recheck the worksheet before saving results.';
      }
      else if (chapterAction) action=state.live?.status==='preparing' ? 'create' : 'chapter';
      else reason='No pending changes for the current Save report action.';
    }
    if (revisionEditing) reason='The revision form has its own save action. Unsaved revision details are excluded.';
    if (chapter?.number===7 && chapterDirty) reason='Use Update equipment info in Chapter 7. Unsaved equipment changes are excluded.';
    if (held) reason='Return to the unsaved chapter to save its text. The current action leaves it unchanged.';
    if (sheet?.pending.length) reason='Unsent results cannot be written to Word.';
    return {action,reason:working ? undefined : reason,worksheetReview:worksheetReview(),async chapters(signal,read) {
      const result:PreviewChapter[]=[];
      if (!working && (action==='none' || action==='worksheet')) return result;
      if (tables.dirty) {
        const chapters=JSON.parse(JSON.stringify(tables.changes(),(key,value)=>key==='preview'?undefined:value));
        result.push({kind:'tables',request:{expected_revision,chapters}});
      }
      if (photos.draft) {
        const {chapter,id,matrix,plan}=photos.draft;
        result.push(await previewPhotos('group',groupPhotoForm(expected_revision,chapter,matrix,id,plan),signal));
      }
      if (working && held) result.push(heldWording(held));
      if (working || (chapterDirty && chapter?.number!==7)) {
        const current=await read?.(signal);
        if (current?.kind==='revision' && current.request.mode==='successor') return [current];
        if (current) result.push(current);
      }
      if (working && chapter?.number!==7) {
        const equipment=retainedEquipmentPreview(state);
        if (equipment) result.push(equipment);
      }
      if (header?.header?.pending && (working || action==='create' || (chapter?.number===0 && !tables.dirty)) &&
          !result.some(item=>item.request.chapter_id===header.id)) {
        result.push({kind:'chapter',request:{expected_revision,chapter_id:header.id,edits:[],
          header_source_sha256:header.header.source_sha256}});
      }
      return result;
    }};
  };
}
