import type {ImportSource,ImportMode} from './ReportImport';
import { useEffect, useRef, useState } from 'react';
import {
  applyReportPreparation, getReportAuthoring, pickReportSource, retainReportCandidate, selectReportBase, getReportProjectInformation, previewReportPreparation, uploadReportSource,
  type ReportAuthoringState, type ReportPreparationRequest, type ReportPreparationPreview, type ReportProjectInformation,
} from '../../api/reportAuthoring';

export async function retainWordSource(
  projectId: string, file: File, role: 'original' | 'layout_reference', revision: number,
  isCurrent: () => boolean, changed: (state: ReportAuthoringState) => void,
) {
  if (!/\.docx$/i.test(file.name)) throw new Error('Select a Word document (.docx).');
  const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
  if (!isCurrent()) return;
  const sha = Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2, '0')).join('');
  const retained = await uploadReportSource(projectId, file, role, revision);
  if (!isCurrent()) return;
  changed(retained);
  const source = retained.sources.filter(item => item.role === role && item.sha256 === sha
    && !('source_locator' in item && item.source_locator)
    && item.file_name.localeCompare(file.name, 'en', { sensitivity: 'accent' }) === 0).at(-1);
  if (!source || retained.revision > revision + 1) throw new Error('The report sources changed. Choose the Word file again.');
  return { source_id: source.source_id, revision: retained.revision };
}

export const preparationFields = (group:ReportPreparationPreview['changes'][number]) => group.fields?.length ? group.fields : [group];

type Review = { chapter?: number; request: ReportPreparationRequest; preview: ReportPreparationPreview; trigger: HTMLElement | null };
type Selection = {mode:'update';output_id:string} | {mode:'import';source:ImportSource;action:ImportMode};

export function useReportPreparation(
  projectId: string, state: ReportAuthoringState | null, disabled: boolean,
  begin: () => (() => void) | null, changed: (state: ReportAuthoringState) => void,
  reportError: (message: string | null) => void, closeImport:()=>void,
) {
  const [information, setInformation] = useState<ReportProjectInformation>();
  const [readError, setReadError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [headerOutput,setHeaderOutput] = useState<string>();
  const [review, setReview] = useState<Review>();
  const [previewing, setPreviewing] = useState(false);
  const [applyError, setApplyError] = useState('');
  const outputId = state?.outputs.at(-1)?.output_id;
  const available = state?.project_id === projectId;
  const owner = useRef<object | null>(null);
  useEffect(() => {
    owner.current = {};
    setHeaderOutput(undefined);
    setPreviewing(false);
    setReview(undefined);
    return () => { owner.current = null; };
  }, [projectId]);
  useEffect(() => {
    let current = true;
    setInformation(undefined);
    setReadError('');
    if (available) {
      getReportProjectInformation(projectId).then(
        value => { if (current) setInformation(value); },
        cause => { if (current) setReadError(cause instanceof Error ? cause.message : 'Unable to load project information.'); },
      );
    }
    return () => { current = false; };
  }, [projectId, available, outputId, attempt]);

  async function retainCandidate(scope:'library'|'project',candidate_id:string,revision:number,isCurrent:()=>boolean) {
    const retained = await retainReportCandidate(projectId,{scope,candidate_id,expected_revision:revision});
    if (!isCurrent()) return;
    const next = await getReportAuthoring(projectId);
    if (!isCurrent()) return;
    changed(next);
    const role = scope === 'project' ? 'original' : 'layout_reference';
    if (next.project_id !== projectId || next.revision !== retained.revision ||
        !next.sources.some(item => item.source_id === retained.source_id && item.role === role)) {
      throw new Error('The saved report selection changed. Refresh the list and select the file again.');
    }
    return retained;
  }

  async function continueCandidate(candidate_id:string) {
    if (disabled || !available || !state) return;
    const release = begin();
    if (!release) return;
    const token = owner.current;
    reportError(null);
    try {
      const retained = await retainCandidate('project',candidate_id,state.revision,() => owner.current === token);
      if (!retained || owner.current !== token) return;
      const next = await selectReportBase(projectId,retained.source_id,retained.revision);
      if (owner.current === token) changed(next);
    } catch (cause) {
      if (owner.current === token) reportError(cause instanceof Error ? cause.message : 'Unable to continue this report. Refresh project files and retry.');
    } finally {release();}
  }

  function acceptPreparation(next:ReportAuthoringState,mode:ReportPreparationRequest['mode']) {
    if (mode==='standard' || mode==='similar') setHeaderOutput(next.outputs.at(-1)?.output_id);
    changed(next);
    setAttempt(n=>n+1);
    setReview(undefined);
    closeImport();
  }

  async function initialize(mode:'standard'|'similar') {
    if (disabled || !available || !state || !outputId) return;
    const release=begin();
    if (!release) return;
    const token=owner.current;
    reportError(null);
    try {
      let request:ReportPreparationRequest;
      let plan:{source_name:string;preview_sha256:string;selected:string[];requires_confirmation:boolean};
      if (mode==='standard') {
        const standard={mode,initialize:true,output_id:outputId,expected_revision:state.revision} as const;
        const preview=await previewReportPreparation(projectId,standard);
        if (owner.current!==token) return;
        if (preview.unchanged) {
          setHeaderOutput(outputId);
          return;
        }
        request=standard;
        plan=preview;
      } else {
        const picked=await pickReportSource(projectId,state.revision);
        if (owner.current!==token || !picked) return;
        const source=picked.state.sources.find(item=>item.source_id===picked.source_id && item.role==='layout_reference');
        if (!source || picked.state.project_id!==projectId || picked.state.outputs.at(-1)?.output_id!==outputId) {
          throw new Error('The report changed during selection. Reload and choose the file again.');
        }
        // Retaining a source can advance the revision even if replacement is declined.
        changed(picked.state);
        request={mode,output_id:outputId,source_id:picked.source_id,expected_revision:picked.state.revision};
        plan={source_name:source.file_name,preview_sha256:picked.preview.preview_sha256,
          selected:picked.selected,requires_confirmation:picked.requires_confirmation};
      }
      if (!Array.isArray(plan.selected) || typeof plan.requires_confirmation!=='boolean') {
        throw new Error('The initialization plan is incomplete. Refresh the report and try again.');
      }
      if (plan.requires_confirmation && !window.confirm(
        'Initialize from '+plan.source_name+'? This replaces the current report and keeps the previous version in history.'
      )) return;
      const next=await applyReportPreparation(projectId,{
        ...request,preview_sha256:plan.preview_sha256,selected:plan.selected,initialize:true,
        confirm_replace:plan.requires_confirmation,
      });
      if (owner.current===token) acceptPreparation(next,mode);
    } catch (cause) {
      if (owner.current===token) reportError(cause instanceof Error ? cause.message : 'Unable to initialize the report. Retry or choose Advanced import from the file actions menu.');
    } finally {release();}
  }

  async function preview(selection: Selection, chapter?: number) {
    if (disabled || !available || !state) return;
    const release = begin();
    if (!release) return;
    const token = owner.current;
    const isCurrent = () => token === owner.current;
    const focused = document.activeElement;
    const trigger = focused?.closest('.report-file-options')?.querySelector('summary')
      ?? (focused instanceof HTMLElement ? focused : null);
    reportError(null);
    setPreviewing(true);
    if (selection.mode === 'update') setAttempt(n => n + 1);
    setApplyError('');
    try {
      let request: ReportPreparationRequest;
      if (selection.mode==='update') {
        request={...selection,expected_revision:state.revision};
      } else {
        if (!outputId) throw new Error('Connect or prepare a report before importing.');
        const {source,action}=selection;
        if (action==='original' && !window.confirm('Use the complete selected project report, including its results? The previous version will remain in Version history.')) return;
        const retained = source.kind==='standard' ? undefined :
          source.kind==='retained' ? {source_id:source.source.source_id,revision:state.revision} :
          source.kind==='local' ? await retainWordSource(projectId,source.file,action==='original'?'original':'layout_reference',
            state.revision,isCurrent,changed) :
          await retainCandidate(source.kind,source.candidate.candidate_id,state.revision,isCurrent);
        if (!isCurrent() || (source.kind!=='standard' && !retained)) return;
        if (action==='original' && retained) {
          const next=await selectReportBase(projectId,retained.source_id,retained.revision,true);
          if (isCurrent()) {changed(next);closeImport();}
          return;
        }
        const common={output_id:outputId,expected_revision:retained?.revision ?? state.revision};
        request=action==='fields' ? {...common,mode:'import',...(retained && {source_id:retained.source_id})} :
          retained ? {...common,mode:'similar',source_id:retained.source_id} : {...common,mode:'standard'};
      }
      const preview = await previewReportPreparation(projectId,request);
      if (isCurrent()) setReview({request,preview,trigger,chapter});
    } catch (cause) {
      if (isCurrent()) reportError(cause instanceof Error ? cause.message : 'Unable to preview this report. Check the source and retry.');
    } finally {
      if (isCurrent()) setPreviewing(false);
      release();
    }
  }

  async function apply(selected: string[]) {
    if (!review || disabled) return;
    if (review.request.expected_revision !== state?.revision) {
      setApplyError('This report changed. Cancel and preview the latest version.');
      return;
    }
    if ((review.request.mode==='standard' || review.request.mode==='similar') &&
        !window.confirm('Replace the entire report with the reviewed content? The previous version will remain in Version history.')) return;
    const release = begin();
    if (!release) return;
    const token = owner.current;
    setApplyError('');
    try {
      const {request,preview}=review;
      const next=await applyReportPreparation(projectId,{
        ...request,preview_sha256:preview.preview_sha256,selected,
        ...((request.mode==='standard' || request.mode==='similar') && request.output_id ? {confirm_replace:true} : {}),
      });
      if (owner.current===token) acceptPreparation(next,request.mode);
    } catch (cause) {
      if (owner.current===token) setApplyError(cause instanceof Error ? cause.message : 'Unable to prepare this report. Try again.');
    } finally {
      release();
    }
  }

  return {
    information, readError, retry: () => setAttempt(n => n + 1),
    suggestUpdate: information?.update_available,
    headerOutput,clearHeader:()=>setHeaderOutput(undefined),
    continueCandidate, initialize, previewing, preview, review, apply, applyError, cancel: () => setReview(undefined),
  };
}
