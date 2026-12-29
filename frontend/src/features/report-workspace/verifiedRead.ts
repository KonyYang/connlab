import {createContext} from 'react';
import {getLiveStatus, type ReportAuthoringState} from '../../api/reportAuthoring';
import type {LocalReview} from './LocalEdits';
import {getReportChapters,type ReportChapter} from '../../api/reportChapters';
import {loadVerifiedWorksheet} from './useWorksheet';
import {reportAccess} from './reportAccess';

type Snapshot = {
  position?:{step:import('./stepLink').StepLink;cell?:import('./ReportVisit').EditedCell};
  state:ReportAuthoringState;
  outline:Awaited<ReturnType<typeof getReportChapters>>;
  worksheet?:Awaited<ReturnType<typeof loadVerifiedWorksheet>>;
};
export const VerifiedReadContext=createContext<Snapshot|undefined>(undefined);

// Sync resolves the version, not the content. Stage the exact response that
// will be installed and check the live target again after the slowest read.
export async function readBeforeDiscard(previous:ReportAuthoringState,next:ReportAuthoringState,review?:LocalReview):Promise<Snapshot> {
  const output=next.outputs.at(-1);
  const live=next.live;
  if (!live || !output || !previous.live || previous.project_id!==next.project_id ||
      next.revision<previous.revision || previous.context.matrix_id!==next.context.matrix_id ||
      previous.context.dl_number!==next.context.dl_number || previous.live.file_name!==live.file_name ||
      !['current','preparing'].includes(live.status) || live.busy || reportAccess(live).locked) {
    throw new Error('The report target changed. Review the project and your local edits before continuing.');
  }
  const [outline,worksheet]=await Promise.all([
    getReportChapters(next.project_id,output.output_id,next.revision),
    next.context.matrix_id && (next.context.steps.length || review?.targets.length)
      ? loadVerifiedWorksheet(next,undefined,review?.targets) : undefined,
  ]);
  if (outline.output_id!==output.output_id || outline.revision!==next.revision || !outline.chapters.length) {
    throw new Error('Could not verify the current report chapters. Your local edits are retained.');
  }
  if (review) checkDiscardScope(review,outline.chapters);
  const status=await getLiveStatus(next.project_id);
  if (status.revision!==next.revision || status.status!==live.status || status.busy || status.protected ||
      status.issued || (status.file_name!==undefined && status.file_name!==live.file_name) ||
      (status.worksheet_review && live.worksheet_review && status.worksheet_review!==live.worksheet_review)) {
    throw new Error('The project report changed during reload. Review your edits and try again.');
  }
  return {state:next,outline,worksheet};
}

export function checkDiscardScope(review:LocalReview,chapters:ReportChapter[]) {
  function fail(title:string):never {
    throw new Error('Cannot uniquely verify '+title+'. Your local edits are retained.');
  }
  function section(number:number|null|undefined,title:string) {
    const found=chapters.filter(item=>item.number===number && (number!==null || item.title===title));
    if (number===undefined || found.length!==1 || !Array.isArray(found[0].blocks)) fail(title);
    return found[0];
  }
  for (const draft of Object.values(review.entries)) {
    const before=review.chapters.filter(item=>item.id===draft.chapter);
    if (before.length!==1) fail(draft.title);
    if (before[0].number===null && review.chapters.filter(item=>item.number===null && item.title===draft.title).length!==1) fail(draft.title);
    const item=section(before[0].number,draft.title);
    const group=draft.photoGroup?.id ?? draft.notes?.group_id;
    if (group) {
      const groups=item.result_photos?.filter(area=>area.group_id===group);
      if (groups?.length!==1 || item.result_photos_warning || groups[0].issue ||
          (draft.photoGroup && !groups[0].photo_plan) ||
          (draft.notes && (groups[0].notes_issue || !groups[0].report_notes))) fail(draft.title);
    } else if (draft.notes && (item.notes_issue || !item.report_notes)) fail(draft.title);
    if (Object.keys(draft.edits).length && before[0].blocks.length && !item.blocks.length) fail(draft.title);
  }
  if (review.equipment && !section(7,'7. Equipment').blocks.some(block=>block.kind==='table')) fail('7. Equipment');
  if (review.targets.length) section(6,'6. Test results');
}
