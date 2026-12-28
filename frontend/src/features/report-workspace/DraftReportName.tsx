import { useRef, useState } from 'react';
import { saveDraftReportName, type ReportAuthoringState } from '../../api/reportAuthoring';
import type { ReportChapter } from '../../api/reportChapters';
import { ActionBar, ActionButton, IconButton } from '../../components/common/Actions';
import { isHeaderField } from './wordHeaderValues';

type Props = {
  state: ReportAuthoringState;
  header?: ReportChapter;
  disabled: boolean;
  beginOperation: () => (() => void) | null;
  onChanged: (state: ReportAuthoringState) => void;
};

export function DraftReportName({ state, header, disabled, beginOperation, onChanged }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [title, setTitle] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const live = state.live;
  const output = state.outputs.at(-1);
  const internalReview=live?.internal && live.status==='current' && live.filename_review;
  if (!live || (!internalReview && live.status !== 'preparing') || live.replacement_pending || !output) return null;
  const prefix = state.context.dl_number + ' ';
  const suffix = ' Report_Rev_A.docx';
  const current = live.file_name.startsWith(prefix) && live.file_name.endsWith(suffix)
    ? live.file_name.slice(prefix.length, -suffix.length) : '';
  const name = prefix + title.trim().replace(/\s+/g, ' ') + suffix;
  const fields = header?.blocks.filter(isHeaderField).filter(b => b.field_key === 'title' && b.header_area === 'first');
  const wordTitle = fields?.length === 1 ? fields[0].text.trim() : '';
  function open() {
    setTitle(current);
    setError('');
    dialog.current?.showModal();
  }

  async function save(outputId: string) {
    if (disabled || saving) return;
    const finish = beginOperation();
    if (!finish) return;
    setSaving(true);
    setError('');
    try {
      const next = await saveDraftReportName(state.project_id, state.revision, outputId, title);
      if (dialog.current) {
        dialog.current.close();
        onChanged(next);
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Check the project folder and try again.');
    } finally {
      setSaving(false);
      finish();
    }
  }

  return <>
    {internalReview ? <ActionButton icon="edit" size="compact" disabled={disabled} aria-haspopup="dialog"
      onClick={open}>Edit draft filename</ActionButton> :
      <IconButton icon="edit" size="standard" disabled={disabled} label="Edit draft filename" aria-haspopup="dialog"
        onClick={open} />}
    <dialog className="report-draft-name" aria-label="Edit draft filename" ref={dialog}
      onCancel={event => { if (saving) event.preventDefault(); }}>
      <label>Product and test wording
        <input value={title} disabled={saving} onChange={event => {setTitle(event.target.value); setError('');}} />
      </label>
      <p>{title.trim() ? name : ''}</p>
      {error && <p role="alert">{error}</p>}
      <ActionBar label="Draft filename actions">
        {!!wordTitle && wordTitle !== title && <ActionButton icon="file" size="compact" disabled={saving}
          onClick={() => { setTitle(wordTitle); setError(''); }}>{internalReview?'Use report title':'Use Word title'}</ActionButton>}
        <ActionButton icon="close" size="compact" disabled={saving} onClick={() => dialog.current?.close()}>Cancel</ActionButton>
        <ActionButton icon="check" variant="primary" size="compact" busy={saving}
          disabled={disabled || !title.trim() || name === live.file_name}
          onClick={() => void save(output.output_id)}>Set filename</ActionButton>
      </ActionBar>
    </dialog>
  </>;
}
