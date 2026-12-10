import { useEffect, useRef, useState } from 'react';
import { checkCustomerReviewCopy, downloadCustomerPart, downloadReportArtifact, openReportOutput,
  type CustomerReportOutput, type ReportAuthoringState } from '../../api/reportAuthoring';
import { getReportDelivery, type ReportDeliveryPreview } from '../../api/reportAuthoringDelivery';
import { CustomerDisclosureReview } from './CustomerDisclosureReview';
import type { ChapterLinks } from './ConsistencyReview';
import { ReportDelivery } from './ReportDelivery';
import { ReportDialog } from './ReportDialog';
import { currentCustomerCopy } from './reportWorkspaceModel';
import { ReportIssueActions, type ReportIssueSection } from './ReportIssueActions';
import './reportCustomerCopy.css';

type Props = {
  projectId: string; state: ReportAuthoringState; disabled: boolean; onChanged: (state: ReportAuthoringState) => void;
  beginOperation?: () => (() => void) | null;
  compact?: boolean;
  chapterLinks?: ChapterLinks;
  onOpenSection?: (section: ReportIssueSection) => void;
};

export function ReportCustomerCopy(props: Props) {
  const { projectId, state, disabled, onChanged, beginOperation, compact } = props;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [editingReview, setEditingReview] = useState(false);
  const [checkTrigger, setCheckTrigger] = useState<HTMLButtonElement | null>(null);
  const [deliveryCheck, setDeliveryCheck] = useState<{ revision: number; preview?: ReportDeliveryPreview; error?: string }>();
  const epoch = useRef(0);
  const output = state.outputs.at(-1);
  const previous = state.customer_outputs?.at(-1);
  const customer = currentCustomerCopy(state);
  const interrupted = !!state.delivery && state.delivery.status !== 'completed';
  useEffect(() => {
    setBusy(false); setError(''); setEditingReview(false);
    return () => { epoch.current++; };
  }, [projectId, state.revision]);

  async function run(action: () => Promise<void>) {
    if (disabled || busy || state.project_id !== projectId) return;
    const release = beginOperation ? beginOperation() : () => undefined;
    if (!release) return;
    const token = epoch.current;
    setBusy(true); setError('');
    try { await action(); }
    catch (cause) {
      if (token === epoch.current) setError(cause instanceof Error ? cause.message : 'Unable to complete the customer copy action.');
    } finally { release(); if (token === epoch.current) setBusy(false); }
  }
  function update(action: () => Promise<ReportAuthoringState>) {
    const token = epoch.current;
    void run(async () => {
      const next = await action();
      if (token === epoch.current && next.project_id === projectId) onChanged(next);
    });
  }
  function download(copy: CustomerReportOutput, part?: string) {
    const token = epoch.current;
    void run(async () => {
      const file = part ? await downloadCustomerPart(projectId, copy.output_id, part) : await downloadReportArtifact(copy.download_url);
      if (token !== epoch.current) return;
      const url = URL.createObjectURL(file.blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = file.fileName || part?.split('/').at(-1) || copy.file_name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  }
  if (!compact && interrupted) return <ReportDelivery {...props} />;
  if (!output) return null;
  const checked = customer?.status === 'package_checked' && customer.audit?.passed;
  const reviewContextChanged = customer?.audit?.issues.some(issue => issue.code === 'review_context_changed') ?? false;
  if (!customer) return <div>
    <p>Choose Convert to customer report to prepare a customer copy of the current internal report.</p>
    {previous && <button className="report-editor-link" type="button" disabled={disabled || busy}
      onClick={() => download(previous)}>Download previous customer copy</button>}
    {error && <p role="alert">{error}</p>}
  </div>;
  if (compact) {
    const { audit, output_id: customerId, artifact } = customer;
    const delivery = deliveryCheck?.revision === state.revision ? deliveryCheck : undefined;
    const findings: { code: string; message: string; location?: string }[] = [
      ...(audit?.issues || []),
      ...(delivery?.preview?.issues || []).filter(issue => issue.code !== 'customer_disclosure_required'),
    ];
    const groups = new Map<string, { message: string; details: Set<string>; matrix: boolean }>();
    for (const issue of findings) {
      const matrix = issue.code === 'coverage_incomplete';
      const message = matrix ? 'Matrix steps and mappings needing review' : issue.message;
      const key = JSON.stringify([issue.code, message]);
      const group = groups.get(key) ?? { message, details: new Set<string>(), matrix };
      const detail = matrix ? issue.message : issue.location;
      if (detail && detail !== 'review') group.details.add(detail);
      groups.set(key, group);
    }
    const unavailable = disabled || busy || interrupted || !artifact;
    function closeCheck() {
      setCheckTrigger(null);
      setError('');
    }
    function check(trigger: HTMLButtonElement) {
      if (!artifact) return;
      void run(async () => {
        setCheckTrigger(trigger);
        setDeliveryCheck(undefined);
        const token = epoch.current;
        const next = await checkCustomerReviewCopy(projectId, {
          expected_revision: state.revision, output_id: customerId, output_sha256: artifact.sha256,
          sensitive_terms: audit?.sensitive_terms ?? [], forbidden_project_ids: audit?.forbidden_project_ids ?? [],
          reviewed_parts: reviewContextChanged ? {} : audit?.reviewed_parts ?? {},
          disclosure_scope_confirmed: !reviewContextChanged && !!audit?.disclosure_scope_confirmed,
          content_review_sha256: reviewContextChanged ? null : audit?.content_review_sha256 ?? null,
        });
        if (token !== epoch.current || next.project_id !== projectId) return;
        let result: NonNullable<typeof deliveryCheck>;
        try {
          const preview = await getReportDelivery(projectId);
          if (preview.customer_output_id !== customerId || preview.expected_revision !== next.revision)
            throw new Error('The report changed during the check. Refresh the report and check again.');
          result = { revision: next.revision, preview };
        } catch (cause) {
          result = { revision: next.revision, error: cause instanceof Error ? cause.message : 'Could not check report consistency. Check again.' };
        }
        if (token === epoch.current) {
          setDeliveryCheck(result);
          onChanged(next);
        }
      });
    }
    const checkError = error || delivery?.error;
    return <section className="report-customer-copy report-customer-shortcut" aria-label="Saved customer report" aria-busy={busy}>
      <div className="report-customer-shortcut-actions">
        <button className="customer-download-path" type="button" aria-label={'Open customer report in Word: ' + customer.file_name}
          title={customer.file_name} disabled={unavailable}
          onClick={() => void run(async () => { await openReportOutput(projectId, customerId); })}>{customer.file_name}</button>
        <button className="ui-secondary-action" type="button" aria-label="Check customer report" disabled={unavailable}
          aria-haspopup="dialog" onClick={event => check(event.currentTarget)}>Check</button>
      </div>
      {!checkTrigger && busy && <p role="status">Opening customer report…</p>}
      {!checkTrigger && error && <p className="report-customer-copy-error" role="alert">{error}</p>}
      {checkTrigger && <ReportDialog title="Customer report check" focusHeading busy={busy}
        returnFocusTarget={checkTrigger} onClose={closeCheck}>
        <div className="report-customer-check-results">
          {busy && <p role="status">Checking customer report…</p>}
          {!busy && checkError && <p className="report-customer-copy-error" role="alert">{checkError}</p>}
          {!busy && !error && groups.size > 0 && <>
            <p role="status">{groups.size} {groups.size === 1 ? 'item' : 'items'} to review</p>
            <ol aria-label="Items to review">{Array.from(groups, ([key, { message, details, matrix }]) => {
              const entries = [...details];
              return <li key={key}>
                {matrix || entries.length > 1
                  ? <details><summary>{message} ({entries.length} {matrix ? 'findings' : 'locations'})</summary>
                    <ul>{entries.map(entry => <li key={entry}>{entry}</li>)}</ul>
                  </details>
                  : <>{entries[0] && <strong>{entries[0]} · </strong>}{message}</>}
              </li>;
            })}</ol>
            <ReportIssueActions issues={findings} disabled={disabled} onOpenSection={props.onOpenSection && (section => {
              closeCheck();
              props.onOpenSection?.(section);
            })} />
          </>}
          {!busy && !checkError && delivery?.preview && !groups.size && <p role="status">Customer report checks passed.</p>}
          <button className="ui-secondary-action" type="button" disabled={busy} onClick={closeCheck}>Close</button>
        </div>
      </ReportDialog>}
    </section>;
  }
  return <section className="report-customer-copy" aria-label="Customer report review">
      <header className="report-customer-copy-header">
        <strong>{customer.file_name}</strong>
        <button className="report-editor-link" type="button" disabled={disabled || busy} onClick={() => download(customer)}>Export customer report</button>
      </header>
      {checked && !editingReview ?
        <ReportDelivery {...props} disabled={disabled || busy}>
          <button className="report-editor-link" type="button" disabled={disabled || busy} onClick={() => setEditingReview(true)}>Review disclosure checks again</button>
        </ReportDelivery> :
        <>
          <CustomerDisclosureReview key={`${projectId}/${customer.output_id}/${state.revision}/${reviewContextChanged}`}
            projectId={projectId} revision={state.revision} internal={output} customer={customer}
            disabled={disabled || busy} check={update} downloadPart={part => download(customer, part)} onOpenSection={props.onOpenSection} />
          {editingReview && <button type="button" className="report-editor-link" disabled={disabled || busy} onClick={() => setEditingReview(false)}>Discard review edits</button>}
        </>}
    {busy && <p role="status">Preparing customer copy…</p>}
    {error && <p className="report-customer-copy-error" role="alert">{error}</p>}
  </section>;
}
