import { useEffect, useRef, useState } from 'react';
import {
  downloadReportArtifact, getReportPhotoImage, type ReportSource, type SamplePhotoDraft, type SamplePhotoTarget, type SampleRowLink,
} from '../../api/reportAuthoring';

type ImageInput = {file:File} | {url:string} | {projectId:string;outputId:string;slot:string};

export function PhotoPreview({image, alt}: {image:ImageInput;alt:string}) {
  const file = 'file' in image ? image.file : undefined;
  const url = 'url' in image ? image.url : undefined;
  const {projectId, outputId, slot} = 'slot' in image ? image : {};
  const [src, setSrc] = useState('');
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const placeholder = useRef<HTMLElement>(null);
  const [visible, setVisible] = useState(() => typeof IntersectionObserver === 'undefined');
  useEffect(() => {
    if (visible || !placeholder.current) return;
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry=>entry.isIntersecting)) setVisible(true);
    }, {rootMargin:'180px'});
    observer.observe(placeholder.current);
    return () => observer.disconnect();
  }, [visible]);
  useEffect(() => {
    if (!visible) return;
    const controller = new AbortController();
    const {signal} = controller;
    let objectUrl = '';
    setSrc('');
    setFailed(false);
    async function load() {
      const blob = file ?? (url ? await downloadReportArtifact(url,signal)
        : await getReportPhotoImage(projectId!, outputId!, slot!, {thumbnail:true,signal})).blob;
      if (!signal.aborted) {
        objectUrl = URL.createObjectURL(blob);
        setSrc(objectUrl);
      }
    }
    load().catch(() => { if (!signal.aborted) setFailed(true); });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [file,url,projectId,outputId,slot,retry,visible]);
  if (failed) return <p role="alert">Could not display {alt}. <button type="button" onClick={() => setRetry(n => n+1)}>Retry preview</button></p>;
  return src ? <img src={src} alt={alt} draggable={false} onError={() => setFailed(true)} /> : <small ref={placeholder}>Loading {alt}…</small>;
}

function name(photo: SamplePhotoDraft['photo']) {
  return 'source_id' in photo ? photo.file_name : photo.name;
}

export function selectionProblem(drafts: Pick<SamplePhotoDraft, 'photo'>[]) {
  if (drafts.length > 40) return 'Save up to 40 photos at a time.';
  let bytes = 0;
  for (const {photo} of drafts) {
    if ('source_id' in photo) continue;
    if (!/\.(png|jpe?g)$/i.test(photo.name) || !photo.size) return 'Choose a non-empty PNG or JPEG file.';
    if (photo.size > 20 * 1024 ** 2) return photo.name + ' exceeds 20 MiB. Choose a smaller photo.';
    bytes += photo.size;
  }
  return bytes > 50 * 1024 ** 2 ? 'Upload up to 50 MiB at a time.' : '';
}

type Props = {
  projectId:string; outputId:string; chapterId:string; target:SamplePhotoTarget; sources:ReportSource[];
  samples:SampleRowLink[]; drafts:SamplePhotoDraft[]; change:(next:SamplePhotoDraft[]) => void; textEdited?:boolean;
};

export function SamplePhotoField({projectId,outputId,chapterId,target,sources,samples,drafts,change,textEdited}: Props) {
  const [replace,setReplace] = useState(false);
  const [error,setError] = useState('');
  const existing = target.kind === 'existing';
  const items = drafts.filter(item => item.target_id === target.id);
  const group = target.id === 'append-' + chapterId;
  const links = target.sample_rows ?? [];
  function add(photos: SamplePhotoDraft['photo'][]) {
    const next = [...drafts,...photos.map(photo => ({target_id:target.id,photo,sample_rows:target.links_changed ? undefined : links}))];
    const issue = selectionProblem(next);
    setError(issue);
    if (!issue && photos.length) change(next);
  }
  function edit(item:SamplePhotoDraft, fields:Partial<SamplePhotoDraft>) {
    change(drafts.map(other => other === item ? {...item,...fields} : other));
  }
  function move(index:number, step:number) {
    const a = items[index], b = items[index+step];
    change(drafts.map(other => other === a ? {...b,group_caption:a.group_caption}
      : other === b ? {...a,group_caption:b.group_caption} : other));
  }
  function remove(item:SamplePhotoDraft) {
    const next = drafts.filter(other => other !== item);
    const following = items[items.indexOf(item)+1];
    if (group && item.group_caption && following && !following.group_caption) {
      const index = next.indexOf(following);
      next[index] = {...following,group_caption:item.group_caption};
    }
    setError('');
    if (existing) setReplace(false);
    change(next);
  }
  const canDrop = target.editable && !textEdited && (!existing || (replace && !items.length));
  return <section className="sample-photo" aria-label={target.label}
    onDragOver={event => event.preventDefault()} onDrop={event => {
      event.preventDefault();
      if (!canDrop) return;
      const files = Array.from(event.dataTransfer.files);
      if (existing && files.length !== 1) setError('Drop one replacement file here.');
      else add(files);
    }}>
    <h4>{target.label}</h4>
    {links.length > 0 && <small>{links.map(s => 'Sample ' + s.row + ' · ' + s.part).join(', ')}</small>}
    {target.links_changed && <p role="alert">Sample details changed. Check this photo against the current table.</p>}
    {existing && target.slot_id && <PhotoPreview image={{projectId,outputId,slot:target.slot_id}} alt={'Current ' + target.label} />}
    {!target.editable ? <p>{target.reason || 'This image can only be edited in Word.'}</p>
      : textEdited ? <p>Restore the placeholder text before adding photos here.</p>
      : existing && !replace && !items.length
        ? <button type="button" className="report-editor-link" onClick={() => setReplace(true)}>Replace {target.label}…</button>
        : (!existing || !items.length) && <div className="sample-photo-pickers">
          <label>{existing ? 'Replacement file' : 'Local photos · choose or drop files here'}
            <input aria-label={(existing ? 'Replace ' : 'Add photos to ') + target.label} type="file" accept=".png,.jpg,.jpeg,image/png,image/jpeg" multiple={!existing} onChange={event => {
              add(Array.from(event.target.files ?? []));
              event.target.value = '';
            }} />
          </label>
          {sources.length > 0 && <label>Project photo
            <select aria-label={'Project photo for ' + target.label} value="" onChange={event => {
              const source = sources.find(item => item.source_id === event.target.value);
              if (source) add([source]);
            }}>
              <option value="">Choose a project photo…</option>
              {sources.map(source => <option key={source.source_id} value={source.source_id}>
                {source.file_name} · {source.sha256?.slice(0,8)}
              </option>)}
            </select>
          </label>}
          {existing && <button type="button" className="report-editor-link" onClick={() => {setReplace(false);setError('');}}>Keep current photo</button>}
        </div>}
    {error && <p role="alert">{error}</p>}
    {existing && !!items.length && <p>Saving this chapter will replace the photo above.</p>}
    {group && !!items.length && <label>Figure caption<input placeholder="Optional" value={items[0].group_caption ?? ''}
      onChange={event => edit(items[0],{group_caption:event.target.value})} /></label>}
    {!!items.length && <div className="sample-photo-list">{items.map((item,index) => {
      const {photo} = item;
      const title = name(photo);
      return <div key={index} className="sample-photo-draft">
        <PhotoPreview image={'source_id' in photo ? {url:photo.download_url} : {file:photo}} alt={'Preview ' + title} />
        {group && index > 0 && <label>Start a new figure at photo {index+1}
          <input placeholder="Leave blank to continue the group" value={item.group_caption ?? ''}
            onChange={event => edit(item,{group_caption:event.target.value})} /></label>}
        <label>Caption for {title}<input value={item.caption ?? ''} placeholder={existing ? 'Leave blank to keep the current caption' : 'Optional'}
          onChange={event => edit(item,{caption:event.target.value})} /></label>
        {!!samples.length && <details><summary>Link samples ({item.sample_rows?.length ?? 0})</summary>
          {samples.map(sample => {
            const selected = item.sample_rows?.some(s => s.row === sample.row && s.part === sample.part) ?? false;
            const label = 'Sample ' + sample.row + ' · ' + sample.part;
            return <label className="sample-photo-link" key={sample.row}>
              <input type="checkbox" aria-label={title+' · '+label} checked={selected}
                onChange={() => {
                  const others = (item.sample_rows ?? []).filter(s => s.row !== sample.row);
                  edit(item,{sample_rows:selected ? others : [...others,sample]});
                }} />{label}</label>;
          })}
        </details>}
        {item.sample_rows?.some(link => !samples.some(s => s.row === link.row && s.part === link.part)) &&
          <button type="button" className="report-editor-link" onClick={() => edit(item,{sample_rows:[]})}>Clear outdated sample links</button>}
        <div className="sample-photo-actions">
          {index > 0 && <button type="button" className="report-editor-link" aria-label={'Move '+title+' earlier'}
            onClick={() => move(index,-1)}>Move earlier</button>}
          {index+1 < items.length && <button type="button" className="report-editor-link" aria-label={'Move '+title+' later'}
            onClick={() => move(index,1)}>Move later</button>}
          <button type="button" className="report-editor-link" onClick={() => remove(item)}>Remove {title}</button>
        </div>
      </div>;
    })}</div>}
  </section>;
}

export function duplicatePhotoNames(drafts:SamplePhotoDraft[]) {
  const names = drafts.map(item => name(item.photo).toLowerCase());
  return new Set(names).size !== names.length;
}
