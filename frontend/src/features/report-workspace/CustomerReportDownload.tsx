import { ActionButton } from "../../components/common/Actions";
import {useEffect, useRef, useState, type ReactNode, type RefObject} from 'react';
import {createPortal} from 'react-dom';
import {downloadStandaloneCustomerReport, readStandaloneCustomerReportJob, type BlobDownloadResponse, type StandaloneCustomerReportJob} from '../../api/client';
import {discardCustomerInput, inspectProjectCustomerSource, inspectUploadedCustomerSource, openSavedCustomerReport,
  previewCustomerDestination, selectLocalCustomerSource, startInspectedCustomerReport, supportsLocalCustomerSelection,
  type CustomerDecisions, type CustomerDestination, type CustomerInspection, type CustomerSaveMode, type WorkingCustomerSource} from '../../api/customerContent';
import {downloadReportArtifact, generateCustomerReviewCopy, type ReportAuthoringState} from '../../api/reportAuthoring';
import {CustomerReportProgress} from '../../components/common/CustomerReportProgress';
import {ToolsFeedback} from '../tools/ToolsFeedback';
import {CustomerContentDialog, confirmedChoices} from './CustomerContentDialog';

type ProjectSource = {kind: 'project'; project: string; name: string; identity: {source_sha256: string}}
  | {kind: 'working'; project: string; name: string; identity: WorkingCustomerSource};
type Source = ProjectSource | {kind: 'upload'; file: File} | {kind: 'local'};
type InspectedSource = {source: Source; inspection: CustomerInspection; destination?: CustomerDestination};
type Download = {read: () => Promise<BlobDownloadResponse>; name: string};
type Props = {
  live?:ReportAuthoringState["live"];
  entryPicker?: RefObject<HTMLInputElement | null>;
  source?: ProjectSource; disabled?: boolean; tools?: boolean;
  begin?: () => (() => void) | null; changed?: (state: ReportAuthoringState) => void;
  renderActions?: (generate: ReactNode, chooseFinishedWord: () => void) => ReactNode;
  primary?: boolean;
};

function requestStatus(error: unknown) {
  return typeof error === 'object' && error !== null && 'status' in error ? Number(error.status) : 0;
}

function hasExpired(error: unknown) {
  return [404,410].includes(requestStatus(error));
}

export function CustomerReportDownload({live,source, disabled, tools, begin, changed, renderActions, entryPicker, primary}: Props) {
  const ownPicker = useRef<HTMLInputElement>(null);
  const picker = entryPicker ?? ownPicker;
  const chooseFinishedFile = Boolean(entryPicker && !source);
  const nativeSelection = tools && supportsLocalCustomerSelection();
  const alive = useRef(true);
  const running = useRef(false);
  const inspectedInput = useRef<string | undefined>(undefined);
  const submitting = useRef(false);
  const release = useRef<(() => void) | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [chooseAgain, setChooseAgain] = useState(false);
  const [downloadFailed, setDownloadFailed] = useState(false);
  const [dialog, setDialog] = useState<(InspectedSource & {draft?: CustomerDecisions}) | null>(null);
  const [destination, setDestination] = useState<CustomerDestination>();
  const [checkingDestination, setCheckingDestination] = useState(false);
  const [destinationError, setDestinationError] = useState('');
  const [saved, setSaved] = useState<StandaloneCustomerReportJob | null>(null);
  const [progress, setProgress] = useState<StandaloneCustomerReportJob | null>(null);
  const [last, setLast] = useState<Download | null>(null);
  const [notices, setNotices] = useState<string[]>([]);
  const [fileName, setFileName] = useState('');
  const [reviewedSource, setReviewedSource] = useState<Source | null>(null);
  const [retryStart, setRetryStart] = useState<{input: InspectedSource; decisions: CustomerDecisions; mode?: CustomerSaveMode} | null>(null);
  const [retryOperation, setRetryOperation] = useState<StandaloneCustomerReportJob | null>(null);
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; if (inspectedInput.current) void discardCustomerInput(inspectedInput.current).catch(() => undefined); release.current?.(); release.current = undefined; };
  }, []);
  const nameOf = (item: Source) => item.kind === 'upload' ? item.file.name : item.kind === 'local' ? '' : item.name;

  function beginAction(clearError = true) {
    if (running.current || disabled) return false;
    const done = begin?.();
    if (begin && !done) return false;
    release.current = done ?? undefined;
    running.current = true;
    setBusy(true);
    if (clearError) setError('');
    return true;
  }
  function finish() {
    running.current = false; submitting.current = false;
    release.current?.(); release.current = undefined;
    if (alive.current) setBusy(false);
  }
  function failed(reason: unknown) {
    if (alive.current) setError(reason instanceof Error ? reason.message : 'Unable to generate the customer report. Try again.');
  }
  async function download(item: Download) {
    setDownloadFailed(false);
    setLast(item);
    let response: BlobDownloadResponse;
    try { response = await item.read(); }
    catch (reason) {
      if (hasExpired(reason)) {
        if (alive.current) setLast(null);
        throw new Error('This download expired. Generate the customer report again.');
      }
      if (alive.current) setDownloadFailed(true);
      throw reason;
    }
    if (!alive.current) return;
    const name = response.fileName || item.name;
    const url = URL.createObjectURL(response.blob);
    const link = document.createElement('a'); link.href = url; link.download = name;
    document.body.appendChild(link);
    try { link.click(); } finally { link.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 0); }
    setFileName(name);
  }
  async function completeJob(started: StandaloneCustomerReportJob) {
    let job = started;
    while (alive.current && (job.status === 'queued' || job.status === 'running')) {
      setProgress(job);
      try { job = await readStandaloneCustomerReportJob(started.operation_id); }
      catch (reason) { if (alive.current) {
        const gone = hasExpired(reason);
        setRetryOperation(gone ? null : started); setProgress(null);
        if (gone) throw new Error('This generation task expired. Generate the customer report again.');
      } throw reason; }
      if (job.status === 'queued' || job.status === 'running') {
        if (alive.current) setProgress(job);
        await new Promise(resolve => window.setTimeout(resolve, 750));
      }
    }
    if (!alive.current) return;
    setProgress(null); setRetryOperation(null);
    if (job.status !== 'completed') throw new Error(tools
      ? `No customer report was created.${job.message ? ' ' + job.message : ''}`
      : job.message || 'Customer report generation failed.');
    setNotices(job.notices || []);
    if (job.saved_path) {
      setSaved(job);
      return;
    }
    const result = {name:job.file_name || 'Customer Report.docx', read:() => downloadStandaloneCustomerReport(job.operation_id)};
    if (tools) setLast(result);
    else await download(result);
  }
  async function generate(input: InspectedSource, decisions: CustomerDecisions, mode?: CustomerSaveMode, draft = decisions) {
    if (submitting.current) return;
    const item = input.source;
    submitting.current = true;
    setDialog(null);
    let reviewAgain = false;
    try {
      if (item.kind === 'working') {
        const target = input.inspection.customer_destination;
        let state: ReportAuthoringState;
        try {
          state = await generateCustomerReviewCopy(item.project, {...item.identity, customer_decisions:decisions,
            select_samples:true, ...(target ? {customer_destination_token:target.token} : {}),
            ...(target?.existing_sha256 && (mode === 'archive' || mode === 'overwrite')
              ? {replace_customer_sha256:target.existing_sha256} : {}),
            ...(mode === 'overwrite' && (!live?.internal || live.structured_content) ? {archive_previous:false} : {})});
        } catch (reason) {
          if (requestStatus(reason) === 409 && target && alive.current) {
            const fresh = await inspectProjectCustomerSource(item.project,item.identity).catch(() => null);
            if (alive.current && fresh?.customer_destination && fresh.customer_destination.token !== target.token) {
              reviewAgain = true;
              setDestinationError('The customer report changed. Review the destination and confirm again.');
              setDialog({source:item,inspection:fresh,draft});
              return;
            }
          }
          throw reason;
        }
        if (!alive.current || state.project_id !== item.project) return;
        const result = state.customer_outputs?.at(-1);
        if (!result || result.parent_output_id !== item.identity.output_id) throw new Error('Generated file does not match this internal report. Refresh and try again.');
        setNotices(result.review_notices || []);
        changed?.(state);
        if (live) return;
        await download({name:result.file_name, read:() => downloadReportArtifact(result.download_url)});
      } else {
        if (!input.inspection.input_id) throw new Error('The checked internal report is unavailable. Select it again.');
        let job: StandaloneCustomerReportJob;
        try {
          job = input.destination
            ? await startInspectedCustomerReport(input.inspection.input_id, decisions, input.destination, mode)
            : await startInspectedCustomerReport(input.inspection.input_id, decisions);
        } catch (reason) {
          const status = requestStatus(reason);
          if (status === 409 && input.destination && alive.current) {
            reviewAgain = true;
            setRetryStart(null);
            setDestination(undefined);
            setDialog({...input, inspection: {...input.inspection, decisions}});
            await checkDestination(input.inspection.input_id, 'The customer report changed. Choose a save option again.');
            return;
          }
          if ((!status || status >= 500) && alive.current) {
            setRetryStart({input,decisions,mode});
            failed(reason);
            return;
          }
          throw reason;
        }
        setRetryStart(null);
        inspectedInput.current = undefined;
        if (alive.current) await completeJob(job);
      }
    } catch (reason) {
      if (alive.current) setRetryStart(null);
      const id = inspectedInput.current; inspectedInput.current = undefined;
      if (id) void discardCustomerInput(id).catch(() => undefined);
      failed(reason);
    } finally {
      if (reviewAgain) submitting.current = false;
      else finish();
    }
  }
  async function checkDestination(id: string, notice = '') {
    setCheckingDestination(true);
    setDestinationError('');
    try {
      const target = await previewCustomerDestination(id);
      if (!target) throw new Error('Could not check the customer report in the source folder.');
      if (alive.current && inspectedInput.current === id) {
        setDestination(target);
        setDestinationError(notice);
      }
    } catch (reason) {
      if (alive.current && inspectedInput.current === id) setDestinationError(
        reason instanceof Error ? reason.message : 'Could not check the customer report in the source folder.');
    } finally {
      if (alive.current) setCheckingDestination(false);
    }
  }
  function resetFeedback() {
    setError(''); setChooseAgain(false); setDownloadFailed(false);
    setLast(null); setSaved(null); setFileName(''); setNotices([]); setProgress(null); setRetryOperation(null); setReviewedSource(null);
    setDestination(undefined); setDestinationError('');
  }
  async function inspect(item: Source, review = false) {
    const local = item.kind === 'local';
    if (!beginAction(!local)) return;
    if (!local) resetFeedback();
    try {
      if (item.kind === 'upload' && !/\.docx$/i.test(item.file.name)) throw new Error('Select an internal Word report in .docx format.');
      const inspection = item.kind === 'local' ? await selectLocalCustomerSource()
        : item.kind === 'upload' ? await inspectUploadedCustomerSource(item.file)
        : await inspectProjectCustomerSource(item.project,item.identity);
      if (!inspection) {
        finish();
        return;
      }
      if (!alive.current) {
        if (inspection.input_id) await discardCustomerInput(inspection.input_id);
        return;
      }
      if (local) resetFeedback();
      inspectedInput.current = inspection.input_id;
      if (local) {
        if (!inspection.input_id) throw new Error('The checked internal report is unavailable. Select it again.');
        setDialog({source:item,inspection});
        await checkDestination(inspection.input_id);
        return;
      }
      if (item.kind === 'working') {
        if (live && !inspection.customer_destination) throw new Error('Could not review the customer report in the project folder.');
        setDialog({source:item,inspection});
        return;
      }
      const choices = confirmedChoices(inspection,inspection.decisions);
      if (inspection.fields.length) setReviewedSource(item);
      if (choices && (!review || !inspection.fields.length)) await generate({source:item,inspection},choices);
      else setDialog({source:item,inspection});
    } catch (reason) {
      if (alive.current && tools && (item.kind === 'upload' || item.kind === 'local')) setChooseAgain(true);
      failed(reason); finish();
    }
  }
  async function retry(action: () => Promise<void>) {
    if (!beginAction()) return;
    try { await action(); } catch (reason) { failed(reason); } finally { finish(); }
  }
  function pick() {
    if (disabled || running.current) return;
    if (nativeSelection) void inspect({kind:'local'});
    else picker.current?.click();
  }
  const feedback = <div className="customer-download-feedback">
    {busy && !dialog && (progress ? <CustomerReportProgress stage={progress.stage} elapsedSeconds={progress.elapsed_seconds} /> :
      <span role="status">Preparing customer report…</span>)}
    {error && <p role="alert">{error}</p>}
    {!busy && chooseAgain && <div>
      <button type="button" className="ui-secondary-action" disabled={disabled} onClick={pick}>Choose another report…</button>
    </div>}
    {notices.length > 0 && <details className="customer-review-notices"><summary>{notices.length} item{notices.length === 1 ? '' : 's'} to review in Word</summary><ul>{notices.map((note,i) => <li key={i}>{note}</li>)}</ul></details>}
    {saved?.saved_path && <div className="customer-download-result" role="status" aria-label="Saved customer report">
      <button type="button" className="customer-download-path" title="Open report in Word" disabled={busy || disabled}
        onClick={() => void retry(() => openSavedCustomerReport(saved.operation_id, 'report'))}>
        {saved.saved_path}
      </button>
    </div>}
    {tools && last ? <div className="customer-download-result">
      <p role="status" aria-label={fileName ? 'Downloaded File' : 'Customer report ready'}>{fileName || last.name}</p>
      <button type="button" className="ui-primary-action" disabled={busy || disabled}
        onClick={() => void retry(() => download(last))}>
        {downloadFailed ? 'Retry download' : fileName ? 'Download again' : 'Download Word report'}
      </button>
    </div> : fileName && <p role="status" aria-label="Downloaded File">{fileName}</p>}
    {!tools && !busy && last && <button type="button" className="report-editor-link" disabled={disabled} onClick={() => void retry(() => download(last))}>{fileName ? 'Download again' : 'Retry download'}</button>}
    {!busy && retryStart && <button type="button" className="report-editor-link" disabled={disabled}
      onClick={() => { if (beginAction()) void generate(retryStart.input,retryStart.decisions,retryStart.mode); }}>Retry generation request</button>}
    {!busy && retryOperation && <button type="button" className="report-editor-link" disabled={disabled}
      onClick={() => void retry(() => completeJob(retryOperation))}>Retry status check</button>}
    {!busy && !retryStart && !retryOperation && reviewedSource && <button type="button" className="report-editor-link" disabled={disabled}
      onClick={() => void inspect(reviewedSource,true)}>Review customer content…</button>}
  </div>;
  const generateProps = {
    disabled: Boolean(disabled || busy || retryStart || retryOperation),
    onClick: () => source ? void inspect(source) : pick(),
  };
  const generateAction = tools || chooseFinishedFile
    ? <button type="button" className={tools ? 'primary-action tools-picker-action' : 'report-editor-link'} {...generateProps}>
        {tools ? 'Generate Customer Report' : 'Create customer copy from a finished Word…'}
      </button>
    : <ActionButton icon="file-export" variant={primary ? "primary" : "secondary"} busy={busy} {...generateProps}>
        Convert to customer report
      </ActionButton>;
  return <>
    {!nativeSelection && <input ref={picker} type="file" accept=".docx" disabled={disabled || busy || !!retryStart || !!retryOperation} hidden aria-label="Select Internal Report" onChange={e => {
      const file = e.target.files?.[0]; e.target.value = ''; if (file) void inspect({kind:'upload',file});
    }}/>}
    {renderActions ? renderActions(generateAction, pick) : generateAction}
    {tools ? <ToolsFeedback>{feedback}</ToolsFeedback> : feedback}
    {dialog && createPortal(<CustomerContentDialog name={nameOf(dialog.source)} inspection={dialog.inspection} draft={dialog.draft}
      projectSave={dialog.source.kind === 'working'} requireBackup={live?.internal && !live.structured_content}
      recoverableOverwrite={live?.structured_content} destination={destination} checkingDestination={checkingDestination} destinationError={destinationError}
      onGenerate={(values,mode,draft) => void generate({...dialog,destination},values,mode,draft)} onCancel={() => {
        const id = inspectedInput.current; inspectedInput.current = undefined;
        if (id) void discardCustomerInput(id).catch(failed);
        setDialog(null); finish(); }}/>, document.body)}
  </>;
}
