import { useState } from 'react';
import type { ReportSource } from '../../api/reportAuthoring';
import { ActionBar, ActionButton, SearchField } from '../../components/common/Actions';
import { PhotoPreview } from './SamplePhotoField';
import { ReportDialog } from './ReportDialog';

type Props = {
  title: string; trigger: HTMLElement; sources: ReportSource[]; replace: boolean;
  close: () => void; chooseLocal: () => void; chooseProject: (items: ReportSource[]) => void;
};

export function SampleGalleryPicker({title, trigger, sources, replace, close, chooseLocal, chooseProject}: Props) {
  const [selected, setSelected] = useState<ReportSource[]>([]);
  const [filter, setFilter] = useState('');
  const visible = sources.filter(item => item.file_name.toLowerCase().includes(filter.trim().toLowerCase()));
  function toggle(item: ReportSource) {
    if (replace) setSelected([item]);
    else setSelected(old => old.includes(item) ? old.filter(source => source !== item) : [...old,item]);
  }
  return <ReportDialog title={title} busy={false} returnFocusTarget={trigger} onClose={close}>
    <ActionBar label="Photo sources">
      <ActionButton icon="folder" onClick={chooseLocal}>Choose local {replace ? 'photo' : 'photos'}…</ActionButton>
      {sources.length > 8 && <SearchField label="Filter project photos" placeholder="Filter project photos"
        value={filter} onChange={event => setFilter(event.target.value)} />}
    </ActionBar>
    <strong>Project photos</strong>
    <div className="sample-gallery-project-list">
      {!visible.length && <p>No matching photos.</p>}
      {visible.map(item => {
        const position = selected.indexOf(item);
        return <label key={item.source_id}>
          <input type={replace ? 'radio' : 'checkbox'} name={replace ? 'replacement' : undefined}
            checked={position >= 0} onChange={() => toggle(item)} />
          <span>{position >= 0 && !replace && <b>{position + 1}. </b>}{item.file_name}</span>
          {position >= 0 && <PhotoPreview image={{url:item.download_url}} alt={'Preview ' + item.file_name} />}
        </label>;
      })}
    </div>
    <ActionBar label="Insert photos" className="report-workspace-dialog-actions">
      <ActionButton onClick={close}>Cancel</ActionButton>
      <ActionButton variant="primary" icon="image" disabled={!selected.length}
        onClick={() => chooseProject(selected)}>{replace ? 'Replace photo' : 'Add selected (' + selected.length + ')'}</ActionButton>
    </ActionBar>
  </ReportDialog>;
}
