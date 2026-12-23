import { ActionButton } from "../../components/common/Actions";
import {useRef} from 'react';
import type {LiveAction,LiveReport} from '../../api/reportAuthoring';
import {ReportDialog} from './ReportDialog';
import './reportHistory.css';

export function ReportHistory({live,busy,canRestore,error,close,action}:{
  live:LiveReport; busy:boolean; canRestore:boolean; error:string; close:()=>void;
  action:(action:LiveAction,id?:string)=>void;
}) {
  const trigger=useRef(document.activeElement instanceof HTMLElement ? document.activeElement : null);
  return <ReportDialog title="Version history" compact busy={busy} returnFocusTarget={trigger.current} onClose={close}>
    {error && <p role="alert">{error}</p>}
    {!live.versions.length && <p>No earlier versions are available.</p>}
    <ol className="report-history-list">
      {live.versions.map(version => {
        const date=new Date(version.created_at);
        const time=Number.isNaN(date.getTime()) ? version.created_at : date.toLocaleString();
        return <li key={[version.output_id,version.reason,version.created_at].join(':')}>
          <div>
            <strong>{version.file_name || time}</strong>
            <small>{version.file_name && <>{time} · </>}{version.reason.replaceAll('_',' ')} · {version.sha256.slice(0,10)}</small>
            {version.archive_name && <small>History/Report/{version.archive_name}</small>}
          </div>
          <ActionButton icon="file" size="compact" disabled={busy} onClick={() => action('preview',version.output_id)}>View in Word</ActionButton>
          {canRestore && version.can_restore !== false && <ActionButton icon="clock" size="compact" disabled={busy} onClick={() => {
            if(window.confirm('Restore the version from '+time+' to '+live.file_name+'? '+(live.can_restore_missing ? 'This will recreate the missing report.' : 'The current report will remain in Version history.')))
              action('restore',version.output_id);
          }}>Restore…</ActionButton>}
        </li>;
      })}
    </ol>
    <ActionButton type="button" disabled={busy} onClick={close}>Close</ActionButton>
  </ReportDialog>;
}
