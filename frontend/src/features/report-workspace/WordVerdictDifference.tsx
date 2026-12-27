import { useRef, useState } from 'react';
import { requestJson } from '../../api/client';
import type { ReportAuthoringState } from '../../api/reportAuthoring';

export type EvidenceActions = {
  disabled?: boolean;
  onChanged?: (next: ReportAuthoringState) => void;
  beginOperation?: () => (() => void) | null;
};

export function WordVerdictDifference({ report, id, actual, expected, disabled, beginOperation, onChanged }: EvidenceActions & {
  report: ReportAuthoringState; id: string; actual: string; expected: string;
}) {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const sha = report.outputs.at(-1)?.artifact?.sha256;
  async function resolve(action: 'keep' | 'restore-verdict') {
    if (!sha || !onChanged || disabled || running.current) return;
    const release = beginOperation ? beginOperation() : () => undefined;
    if (!release) return;
    running.current = true;
    setBusy(true); setError('');
    try {
      const next = await requestJson<ReportAuthoringState>(
        '/api/projects/' + encodeURIComponent(report.project_id) + '/report-workspace/authoring/word-reconciliation/' + action,
        {method:'POST',body:JSON.stringify({expected_revision:report.revision,expected_sha256:sha,result_id:id,actual})}
      );
      onChanged(next);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to resolve this verdict. Reopen the latest report.');
    } finally { running.current = false; setBusy(false); release(); }
  }
  return <div className="report-workspace-action-row">
    <button type="button" disabled={disabled || busy || !sha} onClick={() => void resolve('keep')}>Keep {report.live?.internal?'report':'Word'} verdict ({actual || 'empty'})</button>
    <button type="button" disabled={disabled || busy || !sha} onClick={() => void resolve('restore-verdict')}>Restore confirmed verdict ({expected})</button>
    {error && <p role="alert">{error}</p>}
  </div>;
}
