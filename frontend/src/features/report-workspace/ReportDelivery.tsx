import {reportAccess} from './reportAccess';
import { ActionButton } from "../../components/common/Actions";
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { ConsistencyReview, type ChapterLinks } from './ConsistencyReview';
import { getReportDelivery, reviewReportConsistency, confirmReportRetainedContent, saveReviewedReports, resumeReviewedReportSave,
  type ReportDeliveryPreview, type InterimDeliveryScope, previewInterimDelivery, previewReportConsistency } from '../../api/reportAuthoringDelivery';
import type { ReportAuthoringState } from '../../api/reportAuthoring';
import { boundResourceUrl } from '../../api/runtime';
import { ReleaseConclusion } from './ReleaseConclusion';
import { DeliveryScope } from './DeliveryScope';
import { ReportVisualPreview } from './ReportVisualPreview';
import { ReportIssueActions, type ReportIssueSection } from './ReportIssueActions';

type DeliveryProps = {
  projectId: string; state: ReportAuthoringState; disabled: boolean; onChanged: (state: ReportAuthoringState) => void;
  beginOperation?: () => (() => void) | null;
  children?: ReactNode;
  canConfirmDelivery?: boolean;
  chapterLinks?: ChapterLinks; consistencyOnly?: boolean;
  onOpenSection?: (section: ReportIssueSection) => void;
};
export function ReportDelivery(props: DeliveryProps) {
  const { projectId, state } = props;
  const access = reportAccess(state.live);
  const recovering = !props.consistencyOnly && !state.live?.issued && state.delivery && state.delivery.status !== 'completed';
  if (access.locked && !recovering) return <p role="status">{access.label}</p>;
  const identity = JSON.stringify([projectId, state.context.matrix_id, state.outputs.at(-1)?.output_id, state.customer_outputs?.at(-1)?.output_id]);
  return <ScopedReportDelivery key={identity} {...props} />;
}

function ScopedReportDelivery({ projectId, state, disabled, onChanged, beginOperation, children, canConfirmDelivery = true, onOpenSection, chapterLinks, consistencyOnly }: DeliveryProps) {
  const [scope, setScope] = useState<InterimDeliveryScope | null>(null);
  // Make internal chapter conflicts visible before the customer disclosure check.
  const compareInternal = consistencyOnly || (!canConfirmDelivery && !scope && !!chapterLinks);
  const [preview, setPreview] = useState<ReportDeliveryPreview | null>(null);
  const [newRevisionOf, setNewRevisionOf] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [editingReasons,setEditingReasons] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [contentChecked, setContentChecked] = useState(false);
  const [notes, setNotes] = useState('');
  const sequence = useRef(0);
  const [refresh, setRefresh] = useState(0);
  const dialog = useRef<HTMLDivElement>(null);
  const saveButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (confirming) dialog.current?.querySelector<HTMLButtonElement>('button')?.focus();
  }, [confirming]);
  function cancelSave() {
    setConfirming(false);
    saveButton.current?.focus();
  }
  useEffect(() => {
    const token = ++sequence.current;
    setEditingReasons(false); setPreview(null); setError(''); setConfirming(false); setContentChecked(false); setNotes(''); setBusy(false);
    const internal = state.outputs.at(-1);
    if ((canConfirmDelivery || scope || compareInternal) && state.project_id === projectId
        && (!state.delivery || state.delivery.status === 'completed') && (!scope || scope.steps.length)) {
      const customerId = state.customer_outputs?.filter(item => item.parent_output_id === internal?.output_id).at(-1)?.output_id;
      const identity = internal?.artifact && { expected_revision: state.revision,
        output_id: internal.output_id, output_sha256: internal.artifact.sha256 };
      // StrictMode replays the effect; only its active run should acquire the preview request's project lock.
      queueMicrotask(() => {
        if (token !== sequence.current || (compareInternal && !identity)) return;
        const request = compareInternal && identity
          ? previewReportConsistency(projectId, { ...identity, ...(scope ? { delivery_scope: scope } : {}) })
          : scope && identity ? previewInterimDelivery(projectId, { ...identity, customer_output_id: customerId, delivery_scope: scope })
          : getReportDelivery(projectId);
        void request.then(value => { if (token === sequence.current) setPreview(value); })
          .catch(cause => { if (token === sequence.current) setError(cause instanceof Error ? cause.message : 'Delivery checks unavailable.'); });
      });
    }
    return () => { sequence.current++; };
  }, [projectId, state.revision, refresh, scope, compareInternal, canConfirmDelivery]);
  async function run(work: () => Promise<ReportAuthoringState>, preserveReview = false, afterReview?:()=>void) {
    if (disabled || busy || state.project_id !== projectId) return;
    const release = beginOperation ? beginOperation() : () => undefined; if (!release) return;
    const token = ++sequence.current; setBusy(true); setError('');
    try {
      const next = await work();
      if (token === sequence.current && next.project_id === projectId) { setConfirming(false); afterReview?.(); onChanged(next); }
    } catch (cause) {
      if (token === sequence.current) {
        setError(cause instanceof Error ? cause.message : 'Report save did not finish. Check status and resume.');
        if (preserveReview) return;
        const latest = await getReportDelivery(projectId).catch(() => null);
        if (token === sequence.current) {
          setConfirming(false);
          setPreview(previous => (scope && latest?.operation?.status !== 'saving' ? null : latest) ?? (previous?.operation && previous.operation.status !== 'completed' ? previous : null));
        }
      }
    } finally { release(); if (token === sequence.current) setBusy(false); }
  }
  const internal = state.outputs.at(-1);
  const customer = state.customer_outputs?.find(item => item.output_id === preview?.customer_output_id);
  const pending = state.delivery && state.delivery.status !== 'completed' ? state.delivery : null;
  const operation = pending || preview?.operation || state.delivery;
  if (!consistencyOnly && operation && operation.status !== 'completed') return <section className="report-delivery" aria-label="Resume report save">
    <h3>Finish the previous save</h3>
    <ul>{operation.items.map(item => <li key={item.role}>{item.file_name} · {item.status}</li>)}</ul>
    <button type="button" className="primary-action" disabled={disabled || busy}
      onClick={() => void run(() => resumeReviewedReportSave(projectId, operation.operation_id))}>Resume this report save</button>
    {busy && <p role="status">Resuming report save…</p>}{error && <p role="alert">{error}</p>}
  </section>;
  const picker = <DeliveryScope steps={state.context.steps} matrixId={state.context.matrix_id} value={scope} internalOnly={consistencyOnly}
    disabled={disabled || busy || editingReasons} onChange={value => { ++sequence.current; setConfirming(false); setPreview(null); setScope(value); }} />;
  if (!internal?.artifact) return null;
  const identity = { expected_revision: state.revision, output_id: internal.output_id, output_sha256: internal.artifact.sha256 };
  const review = preview?.consistency;
  const interimFiles = preview?.workspace?.files.flatMap(file =>
    'preview_download_url' in file && typeof file.preview_download_url === 'string'
      ? [{...file, downloadUrl: file.preview_download_url}] : []) ?? [];
  const consistency = <>
    {review && <ConsistencyReview key={review.sha256} review={review} chapterLinks={chapterLinks}
      disabled={disabled || busy} onEditing={setEditingReasons}
      onSubmit={decisions => void run(() => reviewReportConsistency(projectId,{
        ...identity, ...(!compareInternal && preview?.customer_output_id ? {customer_output_id:preview.customer_output_id} : {}),
        ...(scope ? {delivery_scope:scope} : {}), consistency_sha256:review.sha256,decisions,
      }),true)} />}
  </>;
  const needsReview = !!preview?.issues.some(issue=>issue.code==='conclusion_scope_changed');
  const awaitingCustomer = needsReview && (compareInternal || !canConfirmDelivery);
  const hasCopy = state.customer_outputs?.some(item=>item.parent_output_id===internal.output_id);
  const conflict = preview?.issues.find(issue=>issue.code==='conclusion_conflict');
  const nextReview = awaitingCustomer && !conflict && <div className="wording-row">
    <p>{!hasCopy && 'Create the customer copy first. '}Run Check customer report, then confirm Conclusions in Review for release.</p>
    {chapterLinks?.has(6) && <ActionButton icon="reports" size="compact" type="button"
      disabled={disabled || busy || editingReasons} onClick={chapterLinks.get(6)}>View results</ActionButton>}
  </div>;
  const retry = <button type="button" className="report-editor-link" disabled={disabled || busy}
    onClick={() => { if (!editingReasons || window.confirm('Refresh checks and discard unrecorded reasons?')) setRefresh(value => value+1); }}>
    {compareInternal ? 'Refresh chapter checks' : 'Refresh delivery checks'}</button>;
  if (compareInternal) return <section className="report-delivery" aria-label="Check chapter consistency">
    {picker}
    {conflict && <div className="wording-row wording-warning" role="alert">
      <p>{conflict.message}</p>
      {chapterLinks?.has(2) && <ActionButton icon="edit" size="compact" disabled={disabled || busy || editingReasons}
        onClick={chapterLinks.get(2)}>Edit Conclusions</ActionButton>}
    </div>}
    {nextReview}
    {!preview && !error && (!scope || !!scope.steps.length) && <p role="status">Checking chapters…</p>}
    {consistency}
    {preview && !review && <p>Chapter comparison unavailable for this report. Check the current Word file and refresh.</p>}
    {error && <p role="alert">{error}</p>}
    {(preview || error) && retry}
    {!busy && children}
  </section>;
  const saved = canConfirmDelivery && operation?.status === 'completed' && preview?.operation_matches_current;
  if (saved && (!scope || newRevisionOf !== operation.operation_id)) return <section className="report-delivery" aria-label="Saved reports">
    <h3>Delivery recorded</h3><p role="status">The reviewed pair is recorded. Approval submission and issue are separate steps.</p>
    <ul>{operation.items.map(item => <li key={item.role}>{item.file_name}</li>)}</ul>
    {scope && <button type="button" disabled={busy || disabled}
      onClick={() => setNewRevisionOf(operation.operation_id)}>Prepare next Interim revision</button>}
    {picker}{children}
  </section>;
  const checkPair = !!scope?.steps.length && !scope.conclusions_checked;
  const showReview = canConfirmDelivery && !!preview && (needsReview || checkPair);
  const issues = preview?.issues.filter(issue=>!((showReview || awaitingCustomer) && issue.code==='conclusion_scope_changed')
    && !(showReview && issue.code==='scope_review_required'));
  const ready = !!(!showReview && canConfirmDelivery && preview?.can_save && customer && preview.preview_sha256 && !editingReasons
    && !review?.items.some(item => item.blocking || !item.reason?.trim()));
  return <section className="report-delivery" aria-label="Prepare delivery">
    <h3>{ready ? 'Complete delivery' : 'Delivery checks'}</h3>
    {picker}
    {interimFiles.length > 0 && <>
      {!ready && <p>Layout preview only. Complete the checks below before delivery.</p>}
      <ul aria-label="Interim Word previews">{interimFiles.map(file =>
        <li key={file.role}><a href={(import.meta.env.VITE_API_BASE_URL ?? '') + boundResourceUrl(file.downloadUrl)} download>
          {file.file_name}
        </a></li>)}</ul>
    </>}
    {preview?.outside_pending?.length ? <details><summary>{preview.outside_pending.length} outstanding steps outside this scope</summary><ul>{preview.outside_pending.map(step =>
      <li key={JSON.stringify([step.group_id, step.row_id, step.step_token])}>Group {step.group_label} · Step {step.step_token} · {step.test_item}</li>)}</ul></details> : null}
    {!preview && !error && (canConfirmDelivery || !!scope) && (!scope || scope.steps.length > 0) &&
      <p role="status">Checking the current report pair…</p>}
    {issues?.length ? <ul aria-label="Required before delivery">{issues.map((issue, index) =>
      <li key={`${issue.code}-${index}`}>{issue.message}</li>)}</ul> : ready && <p role="status">Delivery checks passed for the selected pair.</p>}
    {consistency}
    {nextReview}
    {showReview && <ReleaseConclusion
      key={JSON.stringify([state.revision,scope?.steps,refresh])}
      projectId={projectId} state={state} outputId={internal.output_id} steps={scope?.steps ?? state.context.steps}
      disabled={disabled || busy || editingReasons || (!!scope && !customer)} interim={!!scope}
      reviewRequired={needsReview} edit={chapterLinks?.get(2)} viewResults={!onOpenSection ? chapterLinks?.get(6) : undefined}
      confirm={save=>{
        const markPair = () => { if (scope) setScope({...scope,conclusions_checked:true}); };
        if (save) void run(save,true,markPair);
        else markPair();
      }}/>}
    <ReportIssueActions issues={preview?.issues.filter(issue=>!(showReview && chapterLinks?.has(2) && issue.code==='conclusion_conflict')) || []} onOpenSection={onOpenSection} disabled={disabled || busy} />
    {preview?.issues.some(item => item.code === 'content_review_required') && <fieldset disabled={disabled || busy}>
      <legend>Retained content of this project</legend><p>This confirmation cannot clear conflicting facts, missing results or inherited content from another project.</p>
      <label className="report-batch-check"><input type="checkbox" checked={contentChecked} onChange={event => setContentChecked(event.target.checked)} />I checked the retained content of this exact project report</label>
      <label>Content review notes<textarea value={notes} onChange={event => setNotes(event.target.value)} /></label>
      <button type="button" disabled={!contentChecked || !notes.trim() || !preview.review_sha256} onClick={() => void run(() => confirmReportRetainedContent(projectId,
        { ...identity, review_sha256: preview.review_sha256!, confirmed_by: 'Lab User', notes }))}>Record retained-content review</button>
    </fieldset>}
    {preview?.issues.some(issue => issue.code === 'internal_visual_required') &&
      <details><summary>Review Internal Report pages</summary><ReportVisualPreview projectId={projectId} state={state} outputId={internal.output_id}
        disabled={disabled || busy} beginOperation={beginOperation} onChanged={onChanged} /></details>}
    {customer && preview?.issues.some(issue => issue.code === 'customer_visual_required') &&
      <details><summary>Review customer copy pages</summary><ReportVisualPreview projectId={projectId} state={state} outputId={customer.output_id}
        disabled={disabled || busy} beginOperation={beginOperation} onChanged={onChanged} /></details>}
    {preview && operation?.status === 'completed' && <p>Earlier delivery records remain available. Check the current versions before delivery.</p>}
    {ready && <ActionButton icon="reports" variant="primary" ref={saveButton} type="button" disabled={disabled || busy} onClick={() => setConfirming(true)}>Complete delivery</ActionButton>}
    {(error || preview && !ready) && retry}
    {confirming && ready && preview && <div className="report-workspace-dialog-backdrop"><div ref={dialog} className="report-workspace-dialog" role="dialog" aria-modal="true" aria-label="Confirm delivery"
      onKeyDown={event => {
        if (event.key === 'Escape' && !busy) { event.preventDefault(); cancelSave(); }
        if (event.key !== 'Tab') return;
        const controls = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)'));
        const first = controls[0], last = controls.at(-1);
        if (!first) event.preventDefault();
        else if (event.shiftKey && document.activeElement === first && last) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
      }}>
      <h4>Complete delivery for this pair?</h4>
      {preview.scope && <p>{scope ? 'New Interim revision' : 'Current Final report'} {preview.revision_id} · Matrix {preview.scope.matrix_id} · {preview.scope.steps.length} steps</p>}
      {scope && <ul>{preview.scope?.steps.map(step => <li key={JSON.stringify([step.group_id, step.row_id, step.step_token])}>Group {step.group_label} · Step {step.step_token} · {step.test_item}</li>)}</ul>}
      <ul>{preview.workspace?.files.map(file => <li key={file.role}>{file.destination || file.file_name}
        {scope && ' · Interim report'}</li>)}</ul>
      <p>{scope ? 'A separate interim pair will be saved for the selected steps.' : 'The current internal and customer reports will be checked and recorded together.'} This does not submit or approve the report.</p>
      <ActionButton type="button" disabled={busy} onClick={cancelSave}>Cancel</ActionButton>
      <ActionButton icon="save" variant="primary" type="button" disabled={disabled || busy || !customer || !preview.preview_sha256} onClick={() => void run(() => saveReviewedReports(projectId,
        { ...identity, ...(scope ? { delivery_scope: scope } : {}), customer_output_id: customer!.output_id, preview_sha256: preview.preview_sha256!, confirmed_by: 'Lab User' }))}>Confirm delivery</ActionButton>
    </div></div>}
    {busy && <p role="status">Saving report review…</p>}{error && <p role="alert">{error}</p>}
    {!busy && (preview || !canConfirmDelivery) && children}
  </section>;
}
