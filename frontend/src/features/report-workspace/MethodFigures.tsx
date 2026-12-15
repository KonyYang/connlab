import { useLayoutEffect, useRef, useState } from 'react';
import type { ChapterBlock, MethodFigure, MethodImage } from '../../api/reportChapters';
import { ActionButton, IconButton } from '../../components/common/Actions';
import { selectionProblem } from './SamplePhotoField';
import './MethodFigures.css';

type Props = {
  block: Extract<ChapterBlock, {kind:'table'}>;
  figures: MethodFigure[];
  onChange: (figures: MethodFigure[]) => void;
};

function readPicture(file:File) {
  return new Promise<string>((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(String(reader.result));
    reader.onerror=()=>reject(new Error('Could not read '+file.name+'. Choose the file again.'));
    reader.readAsDataURL(file);
  });
}

function imageRows(images:MethodImage[]) {
  const rows=new Map<number,MethodImage[]>();
  for (const image of images) {
    const row=rows.get(image.row) ?? [];
    row.push(image);
    rows.set(image.row,row);
  }
  return Array.from(rows.values());
}

function Caption({figure,editing,change}:{
  figure:MethodFigure; editing:boolean; change:(caption:string)=>void;
}) {
  const prefix=figure.id.startsWith('local-') ? '' :
    figure.caption.match(/^\s*(?:fig(?:ure)?s?\.?|图)\s*\d+(?:\s*(?:[~～–&-]|and|to)\s*\d+)?[:.\s]*/i)?.[0] ?? '';
  const description=figure.caption.slice(prefix.length);
  return <span>
    {prefix && <strong>{prefix}</strong>}
    {editing && figure.editable
      ? <input aria-label="Shared figure caption" placeholder="Add a shared caption" value={description}
          onChange={event=>change(prefix+event.target.value)}/>
      : description || (!prefix && 'Method illustration')}
  </span>;
}

export function MethodFigures({block,figures,onChange}:Props) {
  const filePicker=useRef<HTMLInputElement>(null);
  const target=useRef<string | undefined>(undefined);
  const [active,edit]=useState<string>();
  const [removing,confirm]=useState(false);
  const [busy,loading]=useState(false);
  const [error,showError]=useState('');
  const current=useRef<Props>({block,figures,onChange});
  useLayoutEffect(()=>{current.current={block,figures,onChange};});

  function choose(id?:string) {
    const input=filePicker.current;
    if (!input || busy) return;
    target.current=id;
    input.multiple=!id;
    input.click();
  }

  function toggle(id?:string) {
    edit(id===active ? undefined : id);
    confirm(false);
    showError('');
  }

  async function load(files:File[]) {
    if (!files.length) return;
    const input=filePicker.current;
    const replace=target.current;
    const existing=figures.flatMap(g=>g.images).filter(i=>i.id!==replace && i.content);
    const issue=selectionProblem(files.map(photo=>({photo})));
    if (issue) return showError(issue);
    if (existing.length + files.length > 40 || files.reduce((sum,f)=>sum+f.size,0) +
        existing.reduce((sum,i)=>sum+Math.floor((i.content!.split(',')[1]?.length ?? 0)*.75),0) > 50 * 1024**2) {
      return showError('Save up to 40 new images and 50 MiB at a time.');
    }
    loading(true);
    showError('');
    try {
      const contents=await Promise.all(files.map(readPicture));
      // Ignore an upload if the user left this draft before FileReader finished.
      if (filePicker.current!==input || current.current.block.id!==block.id) return;
      const {figures:groups,onChange:update}=current.current;
      if (replace) {
        update(groups.map(group=>({...group,images:group.images.map(image=>
          image.id===replace ? {...image,content:contents[0]} : image)})));
      } else {
        const id='local-'+crypto.randomUUID();
        const images=contents.map((content,index)=>({
          id:'local-'+crypto.randomUUID(),row:Math.floor(index/2),editable:true,content,
        }));
        update([...groups,{id,caption:'',editable:true,images}]);
        toggle(id);
      }
    } catch (problem) {
      showError(problem instanceof Error ? problem.message : 'Select a readable PNG or JPEG.');
    } finally {
      loading(false);
    }
  }

  return <>
    <ActionButton icon="image" variant="quiet" size="compact" className="rt-add-figure"
      busy={busy} onClick={()=>choose()}>Add figure</ActionButton>
    <div className="method-figures" hidden={!figures.length && !error}>
      <input ref={filePicker} type="file" hidden accept="image/jpeg,image/png" aria-label="Method image files"
        onChange={event=>{
          const files=Array.from(event.target.files ?? []);
          event.target.value='';
          void load(files);
        }}/>
      {error && <p role="alert">{error}</p>}
      {figures.map((figure,index)=>{
        const editing=active===figure.id;
        const label=figure.caption || 'Method illustration '+(index+1);
        const rows=imageRows(figure.images);
        return <figure key={figure.id} onKeyDown={event=>{if (event.key==='Escape') toggle();}}>
          <div className="method-figure-images">
            {rows.map(row=><div key={row[0].id}>
              {row.map(image=>image.content || image.preview
                ? <img src={image.content || image.preview} alt={label+' · '+(figure.images.indexOf(image)+1)} key={image.id}/>
                : <span key={image.id}>View this drawing in Word</span>)}
            </div>)}
          </div>
          <figcaption>
            <Caption figure={figure} editing={editing} change={caption=>
              onChange(figures.map(item=>item===figure ? {...figure,caption} : item))}/>
            {(figure.editable || figure.images.some(i=>i.editable)) &&
              <IconButton icon={editing?'close':'more'} variant="quiet" label={'Figure options · '+label}
                aria-expanded={editing} onClick={()=>toggle(figure.id)}/>}
          </figcaption>
          {editing && <div className="method-figure-options">
            {removing ? <>
              <span>Remove this figure and its caption?</span>
              <ActionButton size="compact" onClick={()=>confirm(false)}>Cancel</ActionButton>
              <ActionButton icon="trash" variant="risk" size="compact" disabled={busy}
                onClick={()=>{onChange(figures.filter(g=>g!==figure)); toggle();}}>Remove figure</ActionButton>
            </> : <>
              {figure.images.map((image,i)=>image.editable &&
                <ActionButton key={image.id} icon="image" variant="quiet" size="compact" disabled={busy}
                  onClick={()=>choose(image.id)}>Replace image {i+1}</ActionButton>)}
              {figure.editable
                ? <IconButton icon="trash" variant="risk" label="Remove figure" disabled={busy} onClick={()=>confirm(true)}/>
                : <small>Keep this protected caption in Word.</small>}
            </>}
          </div>}
        </figure>;
      })}
    </div>
  </>;
}
