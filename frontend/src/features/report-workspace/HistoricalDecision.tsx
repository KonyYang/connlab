import type {WorksheetDraft} from '../../api/resultsWorksheet';

export function HistoricalDecision({record}:{record?:WorksheetDraft['historical_decision']}) {
  if (!record) return null;
  const scope=record.reviewed_scope;
  return <details>
    <summary>Historical confirmation</summary>
    <div>{record.confirmed_by} · <time dateTime={record.confirmed_at}>{new Date(record.confirmed_at).toLocaleString()}</time></div>
    {scope?.test && <div>Test · {scope.test}</div>}
    {scope?.phase && <div>Phase · {scope.phase}</div>}
    {scope?.method && <div>Method · {scope.method}</div>}
    {scope?.condition && <div>Condition · {scope.condition}</div>}
    {scope?.requirement && <div>Requirement · {scope.requirement}</div>}
    {scope?.samples && <div>Samples · {scope.samples}</div>}
    {scope?.sample_note && <div>Sample note · {scope.sample_note}</div>}
    {record.observation && record.observation!==record.result && <div>Observation · {record.observation}</div>}
    <div>Result · {record.result}</div>
    <div>Comment · {record.comment}</div>
    {record.comment.trim().toLowerCase()!==record.outcome && <div>Decision · {record.outcome}</div>}
  </details>;
}
