import { useEffect, useRef, useState } from 'react';
import {
  applyReportPreparation, getReportAuthoring, retainReportCandidate, selectReportBase, getReportProjectInformation, previewReportPreparation, uploadReportSource,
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

export type StartOptions = { create:boolean; savePurpose:() => Promise<number|undefined> };
export const preparationFields = (group:ReportPreparationPreview['changes'][number]) => group.fields?.length ? group.fields : [group];

type Review = { chapter?: number; request: ReportPreparationRequest; preview: ReportPreparationPreview; trigger: HTMLElement | null };
type Selection = { mode: 'standard' } | { mode: 'update'; output_id: string }
  | { mode:'library'; candidate_id:string; onRetained:(id:string) => void }
  | { mode: 'similar'; source_id: string } | { mode: 'upload'; file: File; onRetained: (id: string) => void };

export function useReportPreparation(
  projectId: string, state: ReportAuthoringState | null, disabled: boolean,
  begin: () => (() => void) | null, changed: (state: ReportAuthoringState) => void,
  reportError: (message: string | null) => void,
) {
  const [information, setInformation] = useState<ReportProjectInformation>();
  const [readError, setReadError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [createdOutput,setCreatedOutput] = useState<string>();
  const [review, setReview] = useState<Review>();
  const [previewing, setPreviewing] = useState(false);
  const [applyError, setApplyError] = useState('');
  const outputId = state?.outputs.at(-1)?.output_id;
  const available = state?.project_id === projectId;
  const owner = useRef<object | null>(null);
  useEffect(() => {
    owner.current = {};
    setCreatedOutput(undefined);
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

  async function commit(request:ReportPreparationRequest, result:ReportPreparationPreview, selected:string[], token:object|null) {
    try {
      const next = await applyReportPreparation(projectId, {
        ...request, preview_sha256:result.preview_sha256, selected,
      });
      if (owner.current !== token) return;
      if (request.mode !== 'update') setCreatedOutput(next.outputs.at(-1)?.output_id);
      changed(next);
      setAttempt(n => n + 1);
      setReview(undefined);
      return true;
    } catch (cause) {
      if (owner.current === token) setApplyError(cause instanceof Error ? cause.message : 'Unable to prepare this copy. Try again.');
      return false;
    }
  }

  async function preview(selection: Selection, chapter?: number, start?:StartOptions) {
    if ((disabled && !start) || !available || !state) return;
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
      const purposeRevision = await start?.savePurpose();
      if (!isCurrent() || (start && purposeRevision === undefined)) return;
      let request: ReportPreparationRequest;
      if (selection.mode === 'upload' || selection.mode === 'library') {
        const source = selection.mode === 'library'
          ? await retainCandidate('library',selection.candidate_id,state.revision,isCurrent)
          : await retainWordSource(projectId, selection.file, 'layout_reference', state.revision, isCurrent, changed);
        if (!source || !isCurrent()) return;
        selection.onRetained(source.source_id);
        request = { mode: 'similar', source_id: source.source_id, expected_revision: source.revision };
      } else {
        request = { ...selection, expected_revision: state.revision };
      }
      const result = await previewReportPreparation(projectId, request);
      if (!isCurrent()) return;
      const changedSinceLoad = start && (!information?.startup_signature
        || result.startup_signature !== information.startup_signature || result.purpose_revision !== purposeRevision);
      if (start?.create && request.mode === 'standard' && !changedSinceLoad && result.requires_review === false) {
        const selected = result.changes.flatMap(preparationFields).filter(item => item.default).map(item => item.id);
        if (await commit(request,result,selected,token) || !isCurrent()) return;
      }
      const preview = changedSinceLoad ? {...result,warnings:[
        'Project information, the template or Purpose changed since this page loaded. Review the current values before creating the report.',
        ...result.warnings,
      ]} : result;
      setReview({ request, preview, trigger, chapter });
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
      setApplyError('This working copy changed. Cancel and preview the latest version.');
      return;
    }
    const release = begin();
    if (!release) return;
    const token = owner.current;
    setApplyError('');
    try {
      await commit(review.request,review.preview,selected,token);
    } finally {
      release();
    }
  }

  return {
    information, readError, retry: () => setAttempt(n => n + 1),
    suggestUpdate: information?.update_available,
    createdOutput, continueCandidate, previewing, preview, review, apply, applyError, cancel: () => setReview(undefined),
  };
}
