import {useRef, useState, type ReactNode, type Ref} from 'react';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {ReportSave} from './useWorksheetAdoption';
import type {WorksheetGroup} from '../../api/resultsWorksheet';
import type {ResultPhotoEditor} from './ResultPhotos';
import ResultsWorksheet from './ResultsWorksheet';
import {ReportGroupSteps, type EvidencePosition} from './ReportGroupSteps';
import type {LocateEvidence, StepLink} from './StepReportEvidence';
import type {EvidenceActions} from './WordVerdictDifference';

// Some legacy tools read coverage or a retained workbook as soon as they mount.
// Defer that work until requested, but keep the tool's inputs when folded.
export function ResultTool({label, tool, children, element}: {label: string; tool?: string; children: ReactNode; element?:Ref<HTMLDetailsElement>}) {
  const [visited, setVisited] = useState(false);
  return <details ref={element} data-tool={tool} className="report-measurements"
    onToggle={event => { if (event.currentTarget.open) setVisited(true); }}>
    <summary>{label}</summary>
    {visited && children}
  </details>;
}

type Props = {
  projectId: string;
  state: ReportAuthoringState | null;
  reportSave?: ReportSave;
  photoEditor?:ResultPhotoEditor;
  coverageToken?:string;
  step?: StepLink | null;
  startAtTarget?: boolean;
  onStepChange?: (step:StepLink, group:WorksheetGroup)=>void;
  disabled: boolean;
  onPendingChange: (pending: boolean) => void;
  evidence?: EvidenceActions & {onLocate: LocateEvidence; position?:EvidencePosition};
};

export function ReportResultsChapter({projectId, state, step, startAtTarget, onStepChange, disabled, onPendingChange, evidence, reportSave, coverageToken, photoEditor}: Props) {
  // A deep link is consumed by the chapter navigator once. Hold that initial
  // destination for this visit while the worksheet owns subsequent focus.
  const [target] = useState(step ?? null);
  const [current, setCurrent] = useState(target);
  const evidencePanel=useRef<HTMLDetailsElement>(null);
  function openEvidence() {
    const panel=evidencePanel.current;
    if (!panel) return;
    panel.open=true;
    panel.querySelector('summary')?.focus();
    panel.scrollIntoView?.({block:'nearest'});
  }
  if (!target && state && !state.context.matrix_id) return <p>Confirm a Matrix to enter test results.</p>;
  return <>
    <div className="report-results-worksheet">
      <ResultsWorksheet projectId={projectId} target={target} startAtTarget={startAtTarget}
        openEvidence={state?openEvidence:undefined}
        matrixId={state?.context.matrix_id} reportRevision={state?.revision} reportSave={reportSave} photoEditor={photoEditor} disabled={disabled}
        onPendingChange={onPendingChange} onStepChange={(next,group)=>{ setCurrent(next); onStepChange?.(next,group); }} />
    </div>
    {state && <ResultTool label={state.live?.internal?'Step evidence and report differences':'Step evidence and Word differences'} element={evidencePanel}>
      <ReportGroupSteps coverageToken={coverageToken} projectId={projectId} state={state} step={current} {...evidence} />
    </ResultTool>}
  </>;
}
