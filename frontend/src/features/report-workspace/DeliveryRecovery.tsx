import {useEffect, useState} from 'react';
import {getReportDelivery, resumeReviewedReportSave, type ReportDeliveryOperation} from '../../api/reportAuthoringDelivery';

// An interrupted delivery may hold the project write lock and prevent even the first sync.
export function DeliveryRecovery({projectId,disabled,reload}:{
  projectId:string; disabled:boolean; reload:()=>void;
}) {
  const [operation,setOperation]=useState<ReportDeliveryOperation>();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  useEffect(() => {
    let active=true;
    void getReportDelivery(projectId).then(({operation}) => {
      if (active && operation && operation.status !== 'completed') setOperation(operation);
    }).catch(() => {
      // The primary sync error and retry remain visible if the project itself is unavailable.
    });
    return () => {active=false;};
  },[projectId]);
  if (!operation) return null;
  return <section className="report-entry">
    <h2>Finish the interrupted delivery</h2>
    {operation.items.map(item => <p key={item.role}>{item.file_name} · {item.status}</p>)}
    {error && <p role="alert">{error}</p>}
    <button className="ui-primary-action" disabled={busy || disabled} onClick={async () => {
      setBusy(true);
      setError('');
      try {
        await resumeReviewedReportSave(projectId,operation.operation_id);
        reload();
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : 'Unable to resume delivery. Check the project folder and retry.');
      } finally { setBusy(false); }
    }}>Resume delivery</button>
  </section>;
}
