import {useState, type ReactNode} from 'react';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {ReportSave} from './useWorksheetAdoption';
import type {WorksheetGroup} from '../../api/resultsWorksheet';
import ResultsWorksheet from './ResultsWorksheet';
import {ReportGroupSteps, type EvidencePosition} from './ReportGroupSteps';
import type {LocateEvidence, StepLink} from './StepReportEvidence';
import type {EvidenceActions} from './WordVerdictDifference';

// Some legacy tools read coverage or a retained workbook as soon as they mount.
// Defer that work until requested, but keep the tool's inputs when folded.
export function ResultTool({label, tool, children}: {label: string; tool?: string; children: ReactNode}) {
  const [visited, setVisited] = useState(false);
  return <details data-tool={tool} className="report-measurements"
    onToggle={event => { if (event.currentTarget.open) setVisited(true); }}>
    <summary>{label}</summary>
    {visited && children}
  </details>;
}

type Props = {
  projectId: string;
  state: ReportAuthoringState | null;
  reportSave?: ReportSave;
  coverageToken?:string;
  step?: StepLink | null;
  startAtTarget?: boolean;
  onStepChange?: (step:StepLink, group:WorksheetGroup)=>void;
  onPrepare?:()=>void;
  disabled: boolean;
  onPendingChange: (pending: boolean) => void;
  evidence?: EvidenceActions & {onLocate: LocateEvidence; position?:EvidencePosition};
};

export function ReportResultsChapter({projectId, state, step, startAtTarget, onStepChange, onPrepare, disabled, onPendingChange, evidence, reportSave, coverageToken}: Props) {
  // A deep link is consumed by the chapter navigator once. Hold that initial
  // destination for this visit while the worksheet owns subsequent focus.
  const [target] = useState(step ?? null);
  const [current, setCurrent] = useState(target);
  if (!target && state && !state.context.matrix_id) return <p>Confirm a Matrix to enter test results.</p>;
  return <>
    <div className="report-results-worksheet">
      <ResultsWorksheet onPrepare={onPrepare} projectId={projectId} target={target} startAtTarget={startAtTarget}
        reportRevision={state?.revision} reportSave={reportSave} disabled={disabled}
        onPendingChange={onPendingChange} onStepChange={(next,group)=>{ setCurrent(next); onStepChange?.(next,group); }} />
    </div>
    {state && <ResultTool label="Step evidence and Word differences">
      <ReportGroupSteps coverageToken={coverageToken} projectId={projectId} state={state} step={current} {...evidence} />
    </ResultTool>}
  </>;
}
