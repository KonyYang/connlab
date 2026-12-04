import { useEffect, useState } from 'react';
import type { ReportAuthoringState, ReportProjectInformation } from '../../api/reportAuthoring';
import { getReportCoverage, type ReportCoverage } from '../../api/reportAuthoringBatch';
import type { ReportChapter } from '../../api/reportChapters';
import './reportProgress.css';

function pendingCount(chapter:ReportChapter) {
  return chapter.blocks.flatMap(block => block.kind === 'paragraph' ? [block.text] : block.rows.flat())
    .reduce((sum,text) => sum + (text.match(/\[To be (?:confirmed|assigned)\]|\{\{[^{}]+\}\}|\[RECEIVED SAMPLES DATE\]/gi)?.length ?? 0),0);
}

function StepProgress({state}: {state:ReportAuthoringState}) {
  const [coverage,setCoverage] = useState<ReportCoverage>();
  const [failed,setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    getReportCoverage(state.project_id,state.revision).then(
      value => { if (live) setCoverage(value); },
      () => { if (live) setFailed(true); },
    );
    return () => {live = false;};
  },[state.project_id,state.revision]);
  if (failed) return <>Open Group and Step results to check evidence.</>;
  if (!coverage) return <>Checking Matrix steps…</>;
  if (!coverage.has_confirmed_matrix || coverage.matrix_id !== state.context.matrix_id) return <>Reopen the report to check the current Matrix.</>;
  const rows = coverage.rows.filter(row => row.status !== 'not_applicable');
  const written = rows.filter(row => row.status === 'ready' && (row.evidence
    ? row.evidence.length && row.evidence.every(item => item.status === 'applied')
    : row.usable_result_ids.length && row.usable_result_ids.every(id => row.applied_result_ids.includes(id))));
  return <>{written.length} of {rows.length} applicable steps have all linked evidence in Word. Check each Group and Step.</>;
}

export function ReportProgress({state,info,chapters,disabled,choose,delivery}: {
  state:ReportAuthoringState;info?:ReportProjectInformation;chapters:ReportChapter[];disabled:boolean;
  choose:(id:string) => void;delivery?:() => void;
}) {
  const [open,setOpen] = useState(false);
  const matrix = info?.matrix_ready ?? !!state.context.matrix_id;
  const conclusion = chapters.find(item => item.number === 2)?.review?.status;
  const wording = conclusion === 'current' ? 'Conclusion review recorded for its selected scope.'
    : conclusion === 'stale' ? 'Supporting evidence changed. Review the conclusion again.'
    : 'Write and review conclusions after the relevant tests are complete.';
  const steps = [
    [0,'Header','Check the first page and continuation headers.'],
    [1,'Purpose','Review the scope at project start.'],
    [3,'Sample description','Check receipt date, samples and photos.'],
    [4,'Test description',matrix ? 'Compare the test description with the Matrix.' : 'Review the test plan after Matrix confirmation.'],
    [5,'Test methods',matrix ? 'Check methods, conditions and requirements.' : 'Review methods after Matrix confirmation.'],
    [6,'Group and Step results',matrix && open ? <StepProgress key={state.revision} state={state} /> : 'Add results as tests finish.'],
    [2,'Conclusions',wording],
    [7,'Equipment','Check the equipment used.'],
  ] as const;
  return <details className="report-progress" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary><span>Report progress</span>{!matrix && <small> · Start with Header, Purpose and samples</small>}</summary>
    {open && <>
      {!matrix && <p>Confirm the Matrix before filling Chapters 4–6 from the test plan.</p>}
      {info && !info.basic_confirmed && <p>Confirm Basic Information before delivery.</p>}
      {steps.map(([number,label,description]) => {
        const matches = chapters.filter(item => item.number === number);
        if (matches.length !== 1) return null;
        const item = matches[0];
        const pending = pendingCount(item);
        return <div key={number}>
          <button type="button" className="report-editor-link" aria-label={'Open ' + label}
            disabled={disabled} onClick={() => choose(item.id)}>{number}. {label}</button>
          <span>{pending > 0 && <strong>{pending} pending {pending === 1 ? 'field' : 'fields'} · </strong>}{description}</span>
        </div>;
      })}
      {delivery && <div><button type="button" className="report-editor-link" disabled={disabled} onClick={delivery}>Delivery checks</button>
        <span>Review chapter differences and select the scope before completing delivery.</span>
      </div>}
    </>}
  </details>;
}
