import type {WorksheetDraft} from '../../api/resultsWorksheet';

export function HistoricalDecision({record}:{record?:WorksheetDraft['historical_decision']}) {
  if (!record) return null;
  return <details>
    <summary>Historical confirmation</summary>
    <div>{record.confirmed_by} · <time dateTime={record.confirmed_at}>{new Date(record.confirmed_at).toLocaleString()}</time></div>
    <div>Result · {record.result}</div>
    <div>Comment · {record.comment}</div>
    {record.comment.trim().toLowerCase()!==record.outcome && <div>Decision · {record.outcome}</div>}
  </details>;
}
