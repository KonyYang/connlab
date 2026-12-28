import { ActionButton } from '../../components/common/Actions';
import type { TableFormatPreview, TableFormatRequest } from '../../api/reportAuthoring';
import { ReportDialog } from './ReportDialog';

export type TableFormatReview = {
  request: TableFormatRequest;
  preview: TableFormatPreview;
  name: string;
  trigger: HTMLElement | null;
};

export function ReportTableFormat({internal,review, busy, current, close, apply}: {
  internal?:boolean;review: TableFormatReview; busy: boolean; current: boolean; close: () => void; apply: () => void;
}) {
  const {cells} = review.preview;
  return <ReportDialog title="Repair table formatting" compact focusHeading busy={busy}
    returnFocusTarget={review.trigger} onClose={close}>
    <p className="report-format-file"><strong>{review.name}</strong></p>
    {!current ? <p role="alert">The report changed. Close this preview and review the current version.</p> :
      cells ? <>
        <p>Fill missing fonts and sizes in Chapters 3–6. Text and explicit formatting stay intact. The standard closing note stays with the end marker.</p>
        <p>{internal?'This updates the saved internal report. The previous version stays in History. Generated files stay unchanged.':'This updates the project Word file. Restore the previous copy from Version history.'}</p>
      </> : <p>No eligible cells need repair in Chapters 3–6.</p>}
    <div className="report-workspace-action-row">
      <ActionButton disabled={busy} onClick={close}>{cells && current ? 'Cancel' : 'Close'}</ActionButton>
      {current && cells > 0 && <ActionButton icon="save" variant="primary" busy={busy} onClick={apply}>
        Repair {cells} {cells === 1 ? 'cell' : 'cells'}
      </ActionButton>}
    </div>
  </ReportDialog>;
}
