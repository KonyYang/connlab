import { useRef, useState, type CSSProperties, type DragEvent } from 'react';
import type { ReportSource } from '../../api/reportAuthoring';
import { galleryLinks, type GalleryPhoto, type GallerySample, type PhotoPlan } from '../../api/sampleGallery';
import { ActionBar, ActionButton, IconButton } from '../../components/common/Actions';
import { UiIcon } from '../../components/common/UiIcon';
import { PhotoPreview } from './SamplePhotoField';
import { editPhoto, movePhoto, neighbor, splitGroup, type Position } from './sampleGalleryModel';

type Props = {
  projectId: string; outputId: string; plan: PhotoPlan; at: Position; number: number; single: boolean;
  samples: GallerySample[]; sources: ReportSource[]; resultPhoto?:boolean;
  pick: (trigger: HTMLElement) => void;
  change: (next: PhotoPlan, notice?: string, focus?: number | GalleryPhoto) => void;
  onDragStart: (event: DragEvent) => void; onDragEnd: () => void; onDrop: (event: DragEvent) => void;
};

// Word stores rotation in 60,000ths of a degree. Rotate the full preview only,
// leaving the original media and any overlaid Word shapes untouched.
function previewOrientation(photo: GalleryPhoto) {
  const degrees = (photo.rotation ?? 0) / 60000 + (photo.rotation_degrees ?? 0);
  const side = degrees % 90 ? 'diagonal' : degrees % 180 ? 'quarter' : 'normal';
  const style = {
    '--photo-angle':degrees + 'deg',
    '--photo-x':photo.flip_horizontal ? -1 : 1,
    '--photo-y':photo.flip_vertical ? -1 : 1,
  } as CSSProperties;
  return {'data-orientation':side,style};
}

function SampleLinks({number, photo, samples, edit}: {
  number: number; photo: GalleryPhoto; samples: GallerySample[]; edit: (patch: Partial<GalleryPhoto>) => void;
}) {
  const {selected, stale} = galleryLinks(photo,samples);
  const ids = selected.map(item => item.id);
  const apply = (row_ids: string[]) => edit({row_ids, sample_rows:undefined, links_changed:false});
  if (!samples.length && !stale) return null;
  return <div className="sample-gallery-links" role="group" aria-label={'Link samples to Figure ' + number}>
    <strong>Link samples ({ids.length})</strong>
    {samples.map(sample => <label key={sample.id}>
      <input type="checkbox" checked={ids.includes(sample.id)} onChange={event => apply(event.target.checked
        ? [...ids,sample.id] : ids.filter(id => id !== sample.id))} />
      <span>Sample {sample.row} · {sample.part}{sample.description && ' · ' + sample.description}</span>
    </label>)}
    {stale && <ActionButton size="compact" icon="refresh" onClick={() => apply(ids)}>
      {ids.length ? 'Keep these links only' : 'Clear outdated links'}
    </ActionButton>}
  </div>;
}

export function SampleGalleryPhoto(props: Props) {
  const {projectId,outputId,plan,at,number,samples,sources,change} = props;
  const group = plan.groups[at.group];
  const photo = group.photos[at.index];
  const {locked} = group;
  const {selected, stale} = galleryLinks(photo,samples);
  const [expanded, setExpanded] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const [over, setOver] = useState(false);
  const source = sources.find(item => item.source_id === (photo.linked_source_id ?? photo.source_id));
  const image = photo.slot_id ? {projectId,outputId,slot:photo.slot_id} :
    photo.file ? {file:photo.file} : source ? {url:source.download_url} : undefined;
  const name = photo.caption || selected.map(item => item.description || item.part).join(' & ') ||
    source?.file_name || photo.file?.name || photo.missing_file || (props.resultPhoto ? 'Word photo' : 'Sample view');
  const label = 'Figure ' + number;
  const edit = (patch: Partial<GalleryPhoto>) => change(editPhoto(plan,at,patch));

  function transfer(step: 1 | -1) {
    const to = neighbor(plan,at,step);
    if (!to) return;
    setExpanded(false);
    change(movePhoto(plan,at,to), label + ' moved.',photo);
  }
  const draggable = !locked && plan.groups.some(item => !item.locked && (item !== group || group.photos.length > 1));
  return <article aria-label={label} data-single={props.single} data-over={over}
    className="sample-gallery-photo"
    onDragOver={event => {
      if (!locked && event.dataTransfer.types.includes('application/x-connlab-photo')) {
        event.preventDefault();
        setOver(true);
      }
    }}
    onDragLeave={() => setOver(false)}
    onDrop={event => { setOver(false); props.onDrop(event); }}
    onKeyDown={event => {
      if (event.key === 'Escape' && expanded) {
        event.stopPropagation();
        setExpanded(false);
        toggle.current?.focus();
      }
    }}>
    <div className="sample-gallery-preview" draggable={draggable} {...previewOrientation(photo)}
      onDragStart={props.onDragStart} onDragEnd={props.onDragEnd}>
      {photo.preview_unavailable ? <small>Preview this drawing in Word.</small> :
        image ? <PhotoPreview image={image} alt={label + ' · ' + name} /> :
        <p role="alert">Choose {photo.missing_file ?? name} again or remove this photo.</p>}
    </div>
    <div className="sample-gallery-meta">
      {draggable && <span className="sample-gallery-grip" draggable="true" title="Drag to reorder"
        onDragStart={props.onDragStart} onDragEnd={props.onDragEnd}><UiIcon name="grip" /></span>}
      <b>{number}</b>
      <span title={selected.map(item => item.part).join(', ') || source?.file_name}>{name}</span>
      <IconButton ref={toggle} variant="quiet" icon="more" label={'Options for ' + label} data-photo-options
        aria-expanded={expanded} onClick={() => setExpanded(open => !open)} />
    </div>
    {stale && <p role="alert">Review the sample links in {label} options.</p>}
    {expanded && <div className="sample-gallery-options">
      {!locked && <>
        <ActionBar label={'Edit ' + label}>
          {([-1,1] as const).map(step => {
            const destination = neighbor(plan,at,step);
            if (!destination) return null;
            return <ActionButton key={step} size="compact" icon={step < 0 ? 'arrow-up' : 'arrow-down'}
              onClick={() => transfer(step)}>
              {destination.group === at.group ? (step < 0 ? 'Move earlier' : 'Move later') :
                (step < 0 ? 'Move to previous group' : 'Move to next group')}
            </ActionButton>;
          })}
          {at.index < group.photos.length - 1 && <ActionButton size="compact" icon="columns"
            onClick={() => { setExpanded(false); change(splitGroup(plan,{...at,index:at.index + 1}),'Group split.',photo); }}>
            Split after this photo
          </ActionButton>}
          <ActionButton size="compact" icon="refresh" aria-label={'Rotate ' + label + ' clockwise'} onClick={() => {
            const turns = [0,90,180,270] as const;
            edit({rotation_degrees:turns[((photo.rotation_degrees ?? 0)/90 + 1) % 4]});
          }}>Rotate 90°</ActionButton>
          <ActionButton size="compact" icon="image" onClick={event => props.pick(event.currentTarget)}>Replace</ActionButton>
          <ActionButton size="compact" variant="risk" icon="trash" onClick={() =>
            change(movePhoto(plan,at), label + ' removed from this report.',number-(plan.start ?? 1))}>Remove</ActionButton>
        </ActionBar>
        <label title="Alternative text in Word. Split the group for a separate printed caption.">Photo label
          <input maxLength={500} value={photo.caption} placeholder={name} onChange={event => edit({caption:event.target.value})} />
        </label>
      </>}
      <SampleLinks number={number} photo={photo} samples={samples} edit={edit} />
      {locked && !samples.length && !stale && <small>Keep this annotated photo in Word.</small>}
    </div>}
  </article>;
}
