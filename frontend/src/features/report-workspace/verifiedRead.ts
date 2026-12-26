import {createContext} from 'react';
import {getLiveStatus, type ReportAuthoringState} from '../../api/reportAuthoring';
import {getReportChapters} from '../../api/reportChapters';
import {loadVerifiedWorksheet} from './useWorksheet';
import {reportAccess} from './reportAccess';

type Snapshot = {
  state:ReportAuthoringState;
  outline:Awaited<ReturnType<typeof getReportChapters>>;
  worksheet?:Awaited<ReturnType<typeof loadVerifiedWorksheet>>;
};
export const VerifiedReadContext=createContext<Snapshot|undefined>(undefined);

// Sync resolves the version, not the content. Stage the exact response that
// will be installed and check the live target again after the slowest read.
export async function readBeforeDiscard(previous:ReportAuthoringState,next:ReportAuthoringState,target?:import('./stepLink').StepLink):Promise<Snapshot> {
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
    next.context.matrix_id && next.context.steps.length ? loadVerifiedWorksheet(next,undefined,target) : undefined,
  ]);
  if (outline.output_id!==output.output_id || outline.revision!==next.revision || !outline.chapters.length) {
    throw new Error('Could not verify the current Word chapters. Your local edits are retained.');
  }
  const status=await getLiveStatus(next.project_id);
  if (status.revision!==next.revision || status.status!==live.status || status.busy || status.protected ||
      status.issued || (status.file_name!==undefined && status.file_name!==live.file_name) ||
      (status.worksheet_review && live.worksheet_review && status.worksheet_review!==live.worksheet_review)) {
    throw new Error('The project report changed during reload. Review your edits and try again.');
  }
  return {state:next,outline,worksheet};
}
