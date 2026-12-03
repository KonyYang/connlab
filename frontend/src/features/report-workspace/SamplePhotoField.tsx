import { useEffect, useState } from 'react';
import {
  downloadReportArtifact, getReportPhotoImage, type ReportSource, type SamplePhotoDraft, type SamplePhotoTarget,
} from '../../api/reportAuthoring';

type ImageInput = {file:File} | {url:string} | {projectId:string;outputId:string;slot:string};

function PhotoPreview({image, alt}: {image:ImageInput;alt:string}) {
  const file = 'file' in image ? image.file : undefined;
  const url = 'url' in image ? image.url : undefined;
  const {projectId, outputId, slot} = 'slot' in image ? image : {};
  const [src, setSrc] = useState('');
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let current = true;
    let objectUrl = '';
    setSrc('');
    setFailed(false);
    async function load() {
      const blob = file ?? (url ? await downloadReportArtifact(url)
        : await getReportPhotoImage(projectId!, outputId!, slot!)).blob;
      if (current) {
        objectUrl = URL.createObjectURL(blob);
        setSrc(objectUrl);
      }
    }
    load().catch(() => { if (current) setFailed(true); });
    return () => {
      current = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [file,url,projectId,outputId,slot,retry]);
  if (failed) return <p role="alert">Could not display {alt}. <button type="button" onClick={() => setRetry(n => n+1)}>Retry preview</button></p>;
  return src ? <img src={src} alt={alt} onError={() => setFailed(true)} /> : <small>Loading {alt}…</small>;
}

function name(photo: SamplePhotoDraft['photo']) {
  return 'source_id' in photo ? photo.file_name : photo.name;
}

function selectionProblem(drafts: SamplePhotoDraft[]) {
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
  drafts:SamplePhotoDraft[]; change:(next:SamplePhotoDraft[]) => void; textEdited?:boolean;
};

export function SamplePhotoField({projectId,outputId,chapterId,target,sources,drafts,change,textEdited}: Props) {
  const [replace,setReplace] = useState(false);
  const [error,setError] = useState('');
  const existing = target.kind === 'existing';
  const items = drafts.filter(item => item.target_id === target.id);
  const group = target.id === 'append-' + chapterId;
  function add(photos: SamplePhotoDraft['photo'][]) {
    const next = [...drafts,...photos.map(photo => ({target_id:target.id,photo}))];
    const issue = selectionProblem(next);
    setError(issue);
    if (!issue && photos.length) change(next);
  }
  function edit(item:SamplePhotoDraft, fields:Partial<SamplePhotoDraft>) {
    change(drafts.map(other => other === item ? {...item,...fields} : other));
  }
  function remove(item:SamplePhotoDraft) {
    const next = drafts.filter(other => other !== item);
    if (group && item.group_caption && items[1]) {
      const index = next.indexOf(items[1]);
      next[index] = {...items[1],group_caption:item.group_caption};
    }
    setError('');
    if (existing) setReplace(false);
    change(next);
  }
  return <section className="sample-photo" aria-label={target.label}>
    <h4>{target.label}</h4>
    {existing && target.slot_id && <PhotoPreview image={{projectId,outputId,slot:target.slot_id}} alt={'Current ' + target.label} />}
    {!target.editable ? <p>{target.reason || 'This image can only be edited in Word.'}</p>
      : textEdited ? <p>Restore the placeholder text before adding photos here.</p>
      : existing && !replace && !items.length
        ? <button type="button" className="report-editor-link" onClick={() => setReplace(true)}>Replace {target.label}…</button>
        : (!existing || !items.length) && <div className="sample-photo-pickers">
          <label>{existing ? 'Replacement file' : 'Local photos'}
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
        <label>Caption for {title}<input value={item.caption ?? ''} placeholder={existing ? 'Leave blank to keep the current caption' : 'Optional'}
          onChange={event => edit(item,{caption:event.target.value})} /></label>
        <button type="button" className="report-editor-link" onClick={() => remove(item)}>Remove {title}</button>
      </div>;
    })}</div>}
  </section>;
}

export function duplicatePhotoNames(drafts:SamplePhotoDraft[]) {
  const names = drafts.map(item => name(item.photo).toLowerCase());
  return new Set(names).size !== names.length;
}
