import type {ImportSource,ImportMode} from './ReportImport';
import { confirmEquipmentReplacement, finishEquipmentDraftImport, readEquipmentDraftForTemplate } from './ReportEquipmentEditor';
import { useCallback, useEffect, useRef, useState } from 'react';
import { getReportChapters } from '../../api/reportChapters';
import {
  applyReportPreparation, getReportAuthoring, pickReportSource, retainReportCandidate, selectReportBase, getReportProjectInformation, previewReportPreparation, uploadReportSource,
  cancelHistoricalReportReview, reviewHistoricalReport,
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

function transientReference(sourceId: string | null | undefined): sourceId is string {
  return sourceId?.startsWith("reference-review-") ?? false;
}

export function useReportPreparation(
  projectId: string, state: ReportAuthoringState | null, disabled: boolean,
  begin: () => (() => void) | null, changed: (state: ReportAuthoringState) => void,
  reportError: (message: string | null) => void, closeImport:()=>void, templateImportLocked = disabled,
) {
  const [information, setInformation] = useState<ReportProjectInformation>();
  const [readError, setReadError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [headerOutput,setHeaderOutput] = useState<string>();
  const [equipmentOutput,setEquipmentOutput] = useState<string>();
  const [review, setReview] = useState<Review>();
  const [previewing, setPreviewing] = useState(false);
  const [applyError, setApplyError] = useState('');
  const outputId = state?.outputs.at(-1)?.output_id;
  const available = state?.project_id === projectId;
  const reviewRequest = review?.request;
  const referenceId = reviewRequest && 'source_id' in reviewRequest ? reviewRequest.source_id : undefined;
  useEffect(() => {
    if (transientReference(referenceId)) {
      return () => { void cancelHistoricalReportReview(projectId, referenceId).catch(() => undefined); };
    }
  }, [projectId, referenceId]);
  // The chapter editor owns every outline request, including explicit reloads
  // on the same revision. Its parent can consume the accompanying summary once.
  const matrixId = state?.context.matrix_id;
  const pending = useRef<{key:string; request:ReturnType<typeof getReportChapters>} | null>(null);
  const readOutline = useCallback<typeof getReportChapters>((project, output, revision) => {
    const key = JSON.stringify([project, matrixId, output, revision]);
    const request = getReportChapters(project,output,revision).finally(()=>{
      if (pending.current?.request === request) pending.current = null;
    });
    pending.current = {key,request};
    return request;
  }, [matrixId]);
  const revision = state?.revision;
  const owner = useRef<object | null>(null);
  useEffect(() => {
    owner.current = {};
    setHeaderOutput(undefined);
    setEquipmentOutput(undefined);
    setPreviewing(false);
    setReview(undefined);
    return () => { owner.current = null; };
  }, [projectId]);
  useEffect(() => {
    let current = true;
    setInformation(undefined);
    setReadError('');
    if (available) {
      async function loadInformation() {
        const entry = pending.current;
        if (entry && entry.key === JSON.stringify([projectId, matrixId, outputId, revision])) {
          pending.current = null;
          // A missing outline must not prevent diagnosis or template recovery.
          const outline = await entry.request.catch(()=>undefined);
          if (outline && outline.output_id === outputId && outline.revision === revision && outline.information) {
            return outline.information;
          }
          if (!current) return;
        }
        return getReportProjectInformation(projectId);
      }
      void loadInformation().then(
        value => { if (current) setInformation(value); },
        cause => { if (current) setReadError(cause instanceof Error ? cause.message : 'Unable to load project information.'); },
      );
    }
    return () => { current = false; };
  }, [projectId, available, outputId, revision, matrixId, attempt]);

  async function retainCandidate(scope:'library'|'project',candidate_id:string,revision:number,isCurrent:()=>boolean,
    forContentReview = false) {
    const retained = await retainReportCandidate(projectId,{
      scope,candidate_id,expected_revision:revision,...(forContentReview ? {for_content_review:true} : {}),
    });
    if (!isCurrent()) return;
    if (transientReference(retained.source_id)) {
      if (retained.revision !== revision) throw new Error('The report changed. Select the historical report again.');
      return retained;
    }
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

  function acceptPreparation(next:ReportAuthoringState,mode:ReportPreparationRequest['mode'], showEquipment = false) {
    if (mode==='standard' || mode==='similar') {
      const id = next.outputs.at(-1)?.output_id;
      setHeaderOutput(showEquipment ? undefined : id);
      setEquipmentOutput(showEquipment ? id : undefined);
    }
    changed(next);
    setAttempt(n=>n+1);
    setReview(undefined);
    closeImport();
  }

  async function importTemplate(trigger:HTMLElement, currentEquipmentDraft?:string|null) {
    if (templateImportLocked || !available || !state || !outputId) return;
    const draft = readEquipmentDraftForTemplate(projectId, state);
    if (currentEquipmentDraft !== undefined && currentEquipmentDraft !== (draft?.raw ?? null)) {
      reportError('The equipment draft changed in another window. Reopen Chapter 7 before importing.');
      return;
    }
    const release=begin();
    if (!release) return;
    const token=owner.current;
    reportError(null);
    let reference: string | null = null;
    try {
      const picked=await pickReportSource(projectId,state.revision);
      reference=picked?.source_id ?? null;
      if (owner.current!==token) return;
      if (!picked) {
        window.setTimeout(()=>{if (trigger.isConnected) trigger.focus();},0);
        return;
      }
      const validSource=picked.mode==='standard' || transientReference(picked.source_id) ||
        picked.state.sources.some(item=>item.source_id===picked.source_id && item.role==='layout_reference');
      if (!validSource || picked.state.project_id!==projectId || picked.state.outputs.at(-1)?.output_id!==outputId) {
        throw new Error('The report changed during selection. Reload and choose the file again.');
      }
      if (!Array.isArray(picked.selected)) {
        throw new Error('The import plan is incomplete. Refresh the report and try again.');
      }
      // Picking a source can advance the revision even if staging later fails.
      changed(picked.state);
      if (picked.unchanged) {
        if (!draft) setHeaderOutput(outputId);
        return;
      }
      const equipment = picked.preview.equipment;
      const replacingEquipment = !!equipment?.imported_ids.length;
      const hasDetails=draft?.rows.some(row=>row.values && row.values.source!=='word');
      if (replacingEquipment && !confirmEquipmentReplacement(
        draft?.rows.map(row => row.id) ?? equipment.current_ids, equipment.imported_ids, hasDetails,
      )) {
        window.setTimeout(()=>{if (trigger.isConnected) trigger.focus();},0);
        return;
      }
      if (readEquipmentDraftForTemplate(projectId, state)?.raw !== draft?.raw) {
        throw new Error('The equipment draft changed during selection. Review Chapter 7 and choose the template again.');
      }
      const next=await applyReportPreparation(projectId,{
        ...(picked.mode==='similar'?{mode:'similar',source_id:picked.source_id}:{mode:'standard'}),
        output_id:outputId,expected_revision:picked.state.revision,preview_sha256:picked.preview.preview_sha256,
        selected:picked.selected,initialize:true,confirm_replace:false,
        ...(replacingEquipment ? { confirm_equipment_replace: true } : {}),
      });
      if (owner.current===token) {
        finishEquipmentDraftImport(projectId, draft, next, replacingEquipment);
        acceptPreparation(next,picked.mode,!!draft);
      }
    } catch (cause) {
      if (owner.current===token) reportError(cause instanceof Error ? cause.message : 'Unable to import this template. Retry or choose More tools → Advanced import.');
    } finally {
      if (transientReference(reference)) void cancelHistoricalReportReview(projectId, reference).catch(() => undefined);
      release();
    }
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
    let referenceId: string | undefined;
    let keepReference = false;
    try {
      let request: ReportPreparationRequest;
      if (selection.mode==='update') {
        request={...selection,expected_revision:state.revision,...(chapter === 3 ? {scope:'samples' as const} : {})};
      } else {
        if (!outputId) throw new Error('Connect or prepare a report before importing.');
        const {source,action}=selection;
        if (action==='original' && !window.confirm('Use the complete selected project report, including its results? The previous version will remain in Version history.')) return;
        const retained = source.kind==='standard' ? undefined :
          source.kind==='retained' ? {source_id:source.source.source_id,revision:state.revision} :
          source.kind==='local' ? (action === 'original'
            ? await retainWordSource(projectId,source.file,'original',state.revision,isCurrent,changed)
            : await reviewHistoricalReport(projectId, source.file, state.revision)) :
          await retainCandidate(source.kind,source.candidate.candidate_id,state.revision,isCurrent,
            action !== 'original' && !!state.live?.structured_content);
        referenceId=retained?.source_id;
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
      if (isCurrent()) {
        keepReference = true;
        setReview({request,preview,trigger,chapter});
      }
    } catch (cause) {
      if (isCurrent()) reportError(cause instanceof Error ? cause.message : 'Unable to preview this report. Check the source and retry.');
    } finally {
      if (!keepReference && transientReference(referenceId)) {
        void cancelHistoricalReportReview(projectId, referenceId).catch(() => undefined);
      }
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
    readOutline, information, readError, retry: () => setAttempt(n => n + 1),
    suggestUpdate: information?.update_available,
    headerOutput,clearHeader:()=>setHeaderOutput(undefined),
    equipmentOutput,clearEquipment:()=>setEquipmentOutput(undefined),
    continueCandidate, importTemplate,
    previewing, preview, review, apply, applyError, cancel: () => setReview(undefined),
  };
}
