import {createContext, useContext, useLayoutEffect, type DependencyList} from 'react';
import type {PreviewAction, PreviewChapter, PreviewMode, PreviewRequest, PreviewRow} from '../../api/reportPreview';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import {retainedWorksheetInput} from './worksheetEdits';

type WorksheetSnapshot = {
  generatedLayout?:boolean;
  peer?:import('./chapterPeers').PeerSheet;
  pending?:PreviewRow[]; token?:string; blocked?:string; pause?:()=>()=>void; busy?:boolean;
  versions?:PreviewRequest['worksheet_versions']; flush?:(signal:AbortSignal)=>Promise<void>;
  persistCells?:()=>void;
};
type ChapterReader = (signal:AbortSignal)=>PreviewChapter | Promise<PreviewChapter|undefined> | undefined;
type WorksheetReader = ()=>WorksheetSnapshot;
type Readers = {chapter?:ChapterReader; worksheet?:WorksheetReader};
export type PreviewInputs = Readers & {independentText?:boolean;invalidate?:()=>void;onActiveChange:(open:boolean)=>void};

// Only readers are shared. Editors keep ownership of their buffers and save controls.
export const PreviewContext = createContext<PreviewInputs|null>(null);

export function usePreviewInvalidation(inputs:DependencyList) {
  const channels=useContext(PreviewContext);
  useLayoutEffect(()=>{
    channels?.invalidate?.();
    return ()=>channels?.invalidate?.();
  },inputs);
}

export function usePreviewReader<K extends keyof Readers>(key:K, read:Readers[K], inputs:DependencyList) {
  const channels=useContext(PreviewContext);
  useLayoutEffect(()=>{
    if (!channels) return;
    const readers:Readers=channels;
    readers[key]=read;
    return ()=>{delete readers[key];};
  });
  usePreviewInvalidation(inputs);
}

export type PreviewScope = {
  action:PreviewAction; reason?:string; worksheetReview?:string;
  worksheetVersions?:PreviewRequest['worksheet_versions'];
  chapters:(signal:AbortSignal,read?:ChapterReader)=>Promise<PreviewChapter[]>;
};
export type ScopeReader = (mode:PreviewMode,sheet?:WorksheetSnapshot)=>PreviewScope;

export async function previewRequest(state:ReportAuthoringState, mode:PreviewMode, inputs:PreviewInputs,
    scope:ScopeReader|undefined, signal:AbortSignal):Promise<PreviewRequest> {
  const sheet=mode==='save'?inputs.worksheet?.():undefined;
  const plan=mode==='save'?scope?.(mode,sheet):undefined;
  const output=state.outputs.at(-1);
  const action=plan?.action ?? 'none';
  const chapters=plan ? await plan.chapters(signal,inputs.chapter) : [];
  signal.throwIfAborted();
  return {
    expected_revision:state.revision,output_id:output?.output_id ?? null,output_sha256:output?.artifact?.sha256 ?? null,
    matrix_id:state.context.matrix_id || null,mode,action,chapters,
    worksheet:mode==='write'?[]:sheet?.pending ?? retainedWorksheetInput(state.project_id,state.context.matrix_id),
    worksheet_versions:sheet?.versions ?? plan?.worksheetVersions,
    token:sheet?.token ?? '',plan_id:'',
    worksheet_review:plan?.worksheetReview ?? state.live?.worksheet_review ?? '',
    creation_review:state.live?.creation_review ?? '',
    reason:plan?.reason ?? (scope ? '' : 'No report file is ready to create or update.'),
  };
}
