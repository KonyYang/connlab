import { useEffect, useState } from 'react';
import { previewReportPreparation, type ReportPreparationPreview } from '../../api/reportAuthoring';
import { ActionButton } from '../../components/common/Actions';

// The scope, match policy and stale-source check are the same as the selective
// import dialog. Re-open against current project data before the operator applies.
export function useSampleDifferences(projectId:string,outputId:string,revision:number,
  compare?:()=>void, disabled=false) {
  const [result,setResult] = useState<ReportPreparationPreview|null>();
  const enabled = !!compare && !!outputId;
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    const update = () => {
      void previewReportPreparation(projectId,{mode:'update',output_id:outputId,expected_revision:revision,scope:'samples'})
        .then(data=>{ if (active) setResult(data ?? null); })
        .catch(()=>{ if (active) setResult(null); });
    };
    const timer = window.setTimeout(update, 120);
    return () => { active=false; window.clearTimeout(timer); };
  }, [projectId, outputId, revision, enabled]);
  const fields = result?.changes.flatMap(item=>item.fields ?? [item]) ?? [];
  const differences: Record<string,string> = {};
  for (const item of fields) {
    const match = /^sample\.(\d+\.\d+)$/.exec(item.id);
    if (match) differences[match[1]] = item.proposed;
  }
  const count = fields.length;
  const label = count ? count + (count === 1 ? ' difference' : ' differences') :
    result === null ? 'Retry comparison' : 'Check sample details';
  const show = enabled && (count || result === null || result?.warnings?.length);
  const toolbar = show ? <ActionButton icon="refresh" className="sg-difference-link" aria-label={label} variant="quiet" size="compact" disabled={disabled}
    title={disabled ? 'Save or discard edits before comparing with Basic Information' : 'Compare with Basic Information'}
    onClick={compare}>{count ? <>{count}<span>{count===1?'difference':'differences'}</span></> : label}</ActionButton> : null;
  return {toolbar,differences};
}
