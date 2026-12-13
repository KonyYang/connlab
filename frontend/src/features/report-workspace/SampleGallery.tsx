import { useLayoutEffect, useRef, useState, type DragEvent } from 'react';
import type { ReportSource } from '../../api/reportAuthoring';
import { figureLabel, type GalleryPhoto, type GallerySample, type PhotoGroup, type PhotoPlan } from '../../api/sampleGallery';
import { ActionBar, ActionButton } from '../../components/common/Actions';
import { UiIcon } from '../../components/common/UiIcon';
import { selectionProblem } from './SamplePhotoField';
import { SampleGalleryPicker } from './SampleGalleryPicker';
import { SampleGalleryPhoto } from './SampleGalleryPhoto';
import {
  firstFigure, mergePrevious, movePhoto, photoRows, placePhotos, type Destination, type Position,
} from './sampleGalleryModel';
import './sampleGallery.css';

type Props = {
  projectId: string; outputId: string; sources: ReportSource[]; samples: GallerySample[];
  plan: PhotoPlan; change: (plan: PhotoPlan) => void; disabled?: boolean;
};
type Picker = {at: Destination; trigger: HTMLElement};
type Undo = {previous: PhotoPlan; current: PhotoPlan; message: string};

function Layout({group, index, change}: {
  group: PhotoGroup; index: number; change: (layout: PhotoGroup['layout']) => void;
}) {
  const count = group.photos.length;
  const rows = photoRows(count,group.layout);
  const summary = rows.length <= 4 ? rows.join(' + ') : rows.length + ' rows';
  return <label className="sample-gallery-layout">
    <UiIcon name="layout" /> Layout {summary}
    <UiIcon name="chevron-down" />
    <select className="cl-select" aria-label={'Layout for group ' + (index + 1)} value={group.layout}
      onChange={event => change(event.target.value as PhotoGroup['layout'])}>
      <option value="auto">Auto · {photoRows(count,'auto').join(' + ')}</option>
      <option value="single">One per row</option>
      <option value="pairs">Two per row</option>
      <option value="first">One above pairs</option>
    </select>
  </label>;
}

export function SampleGallery({projectId,outputId,plan,change,samples,sources,disabled}: Props) {
  const {groups} = plan;
  const [picker,setPicker] = useState<Picker>();
  const [error,setError] = useState('');
  const [undo,setUndo] = useState<Undo>();
  const gallery = useRef<HTMLElement>(null);
  const focusAfter = useRef<number | undefined>(undefined);
  const local = useRef<HTMLInputElement>(null);
  const destination = useRef<Destination>({group:0});
  const dragging = useRef<Position | null>(null);
  const byName = new Map(sources.filter(source => source.role === 'photo' && /\.(png|jpe?g)$/i.test(source.file_name))
    .map(source => [source.file_name.toLowerCase(),source]));
  const available = Array.from(byName.values());
  const newGroup = groups.findIndex(group => !group.photos.length && !group.locked);
  const next = newGroup < 0 ? groups.length : newGroup;

  useLayoutEffect(() => {
    if (focusAfter.current === undefined || !gallery.current) return;
    const options = gallery.current.querySelectorAll<HTMLButtonElement>('[data-photo-options]');
    const target = options[Math.min(focusAfter.current,options.length-1)];
    (target ?? gallery.current.querySelector<HTMLButtonElement>('[data-add-photos]'))?.focus();
    focusAfter.current = undefined;
  },[plan]);

  function update(value: PhotoPlan, message?: string, focus?: number | GalleryPhoto) {
    if (disabled || value === plan) return;
    focusAfter.current = typeof focus === 'object' ? value.groups.flatMap(g => g.photos).indexOf(focus) : focus;
    setError('');
    setUndo(message ? {previous:plan,current:value,message} : undefined);
    change(value);
  }
  function editGroup(index: number, edits: Partial<PhotoGroup>) {
    update({...plan,groups:groups.map((group,i) => i === index ? {...group,...edits} : group)});
  }
  function insert(at: Destination, photos: GalleryPhoto[]) {
    if (disabled) return;
    if (groups[at.group]?.locked) {
      setError('Add a group to keep the existing Word annotations in place.');
      return;
    }
    const result = placePhotos(plan,at,photos);
    const all = result.groups.flatMap(group => group.photos);
    const files = all.flatMap(item => item.file ? [{photo:item.file}] : []);
    const issue = all.length > 40 ? 'Save up to 40 photos at a time.' : selectionProblem(files);
    if (issue) setError(issue);
    else if (at.index === undefined) update(result);
    else update(result,'Photo replaced.',result.groups[at.group].photos[at.index]);
  }
  function localPhotos(at: Destination) {
    if (disabled || !local.current) return;
    destination.current = at;
    local.current.multiple = at.index === undefined;
    local.current.click();
  }
  function pick(at: Destination, trigger: HTMLElement) {
    setError('');
    if (available.length) setPicker({at,trigger});
    else localPhotos(at);
  }
  function dropFiles(event: DragEvent, group: number) {
    event.preventDefault();
    event.stopPropagation();
    const files = Array.from(event.dataTransfer.files);
    if (files.length) insert({group},files.map(file => ({file,caption:''})));
  }
  function dropPhoto(event: DragEvent, at: Position) {
    const from = dragging.current;
    if (!from) return;
    event.preventDefault();
    event.stopPropagation();
    dragging.current = null;
    if (from.group !== at.group || from.index !== at.index) update(movePhoto(plan,from,at),'Photo moved.');
  }

  function additions(index: number) {
    return <ActionButton icon="image" size="compact" data-add-photos
      aria-label={groups.length > 1 ? 'Add photos to group ' + (index+1) : undefined}
      onClick={event => pick({group:index},event.currentTarget)}>
      Add photos {available.length > 0 && <UiIcon name="chevron-down" />}
    </ActionButton>;
  }
  function layout(group: PhotoGroup, index: number) {
    if (group.locked || group.photos.length < 2) return null;
    return <Layout group={group} index={index} change={layout => editGroup(index,{layout})} />;
  }
  const single = groups.length === 1 ? groups[0] : undefined;
  const photos = groups.flatMap(group => group.photos);
  const fileNames = photos.flatMap(item => item.file ? [item.file.name.toLowerCase()] : []);
  const locked = groups.some(group => group.locked);
  return <section ref={gallery} className="sample-gallery" aria-label="Sample photos" inert={disabled}
    onDragOver={event => event.preventDefault()}
    onDrop={event => dropFiles(event,single && !single.locked ? 0 : next)}>
    <ActionBar label="Sample photo controls">
      <h3>Sample photos</h3>
      {single && layout(single,0)}
      {photos.length > 0 && <ActionButton icon="plus" size="compact" variant="quiet"
        onClick={event => pick({group:next},event.currentTarget)}>Add group</ActionButton>}
      {groups.length <= 1 && !single?.locked && additions(0)}
    </ActionBar>
    <input hidden ref={local} type="file" aria-label="Local sample photos" accept=".png,.jpg,.jpeg,image/png,image/jpeg"
      onChange={event => {
        const files = Array.from(event.target.files ?? []);
        event.target.value = '';
        if (files.length) {
          setPicker(undefined);
          insert(destination.current,files.map(file => ({file,caption:''})));
        }
      }} />
    {picker && <SampleGalleryPicker title={picker.at.index !== undefined ? 'Replace sample photo' :
      'Add photos to group ' + (picker.at.group+1)} trigger={picker.trigger} sources={available}
      replace={picker.at.index !== undefined} close={() => setPicker(undefined)}
      chooseLocal={() => localPhotos(picker.at)} chooseProject={items => {
        setPicker(undefined);
        insert(picker.at,items.map(item => ({source_id:item.source_id,caption:''})));
      }} />}
    {error && <p role="alert">{error}</p>}
    {undo && undo.current === plan && <div className="sample-gallery-undo" role="status">
      {undo.message} <ActionButton icon="refresh" size="compact" variant="quiet"
        onClick={() => update(undo.previous,undefined,0)}>Undo</ActionButton>
    </div>}
    {new Set(fileNames).size < fileNames.length &&
      <p role="status">Photos share a file name. Give different images unique names before saving.</p>}
    {locked && <p role="status">Word keeps existing annotations and image positions. Preview Word to check the final layout.</p>}
    {!photos.length && <small className="sample-gallery-empty">Drop PNG or JPEG files here</small>}

    {groups.map((group,g) => {
      const first = firstFigure(plan,g);
      const count = group.photos.length;
      const caption = figureLabel(first,count);
      const rows = photoRows(count,group.layout);
      return <section className="sample-gallery-group" key={g} aria-label={'Photo group ' + (g+1)}
        onDrop={event => dropFiles(event,g)}>
        {groups.length > 1 && <ActionBar label={'Group ' + (g+1) + ' controls'}>
          <strong>Group {g+1}</strong>
          {!group.locked && <>
            {g > 0 && !groups[g-1].locked &&
              <ActionButton icon="columns" size="compact" variant="quiet"
                onClick={() => update(mergePrevious(plan,g),'Groups merged.',group.photos[0])}>Merge with previous</ActionButton>}
            {layout(group,g)}
            {additions(g)}
          </>}
        </ActionBar>}
        {!count && group.caption.trim() && <ActionBar label={'Reserved caption ' + (g+1)}>
          <span>Reserved caption · {group.caption}</span>
          <ActionButton size="compact" icon="trash" variant="risk" aria-label={'Remove empty caption ' + (g+1)}
            onClick={() => update({...plan,groups:groups.filter(item => item !== group)},'Caption removed.',0)}>
            Remove empty caption
          </ActionButton>
        </ActionBar>}
        {count > 0 && <>
          <div className="sample-gallery-images">
            {group.photos.map((photo,index) => {
              const at = {group:g,index};
              const alone = group.layout === 'single' || (index === 0 && rows[0] === 1)
                || (index === count-1 && rows.at(-1) === 1);
              return <SampleGalleryPhoto key={photo.slot_id ?? (index + '-' + (photo.source_id ?? photo.file?.name))}
                {...{projectId,outputId,plan,at,samples,sources}} number={first + index} single={alone}
                pick={trigger => pick(at,trigger)} change={update}
                onDragStart={event => {
                  if (group.locked || disabled) return;
                  dragging.current = at;
                  event.dataTransfer.effectAllowed = 'move';
                  event.dataTransfer.setData('application/x-connlab-photo',String(first + index));
                }}
                onDragEnd={() => { dragging.current = null; }}
                onDrop={event => dropPhoto(event,at)} />;
            })}
          </div>
          <label className="sample-gallery-caption">
            <strong>{caption}:</strong>
            <textarea rows={1} maxLength={2000} value={group.caption} placeholder="Sample views"
              onPaste={event => {
                const field = event.currentTarget;
                if (field.selectionStart || field.selectionEnd !== field.value.length) return;
                const text = event.clipboardData.getData('text/plain');
                const title = text.replace(/^\s*(?:fig(?:ure)?s?\.?|图)\s*\d+(?:\s*(?:[~～–&-]|and)\s*\d+)?\s*[:：]\s*/i,'');
                if (title !== text) {
                  event.preventDefault();
                  editGroup(g,{caption:title.trim()});
                }
              }}
              onChange={event => editGroup(g,{caption:event.target.value})} />
          </label>
          {group.caption.length > 2000 && <p role="alert">Shorten this caption to 2,000 characters before saving.</p>}
        </>}
      </section>;
    })}
  </section>;
}
