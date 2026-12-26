import {useEffect, useLayoutEffect, useRef, useState} from 'react';
import {ActionBar,ActionButton,IconButton} from '../../components/common/Actions';
import {getMeasurementInventory, type MeasurementReview, type ImportSelection} from '../../api/measurementImport';
import type {ReportInventory} from '../../api/reportAuthoringBatch';
import {inventoryStatus} from './inventoryStatus';

function toggle(values:string[],key:string) {
  return values.includes(key)?values.filter(v=>v!==key):[...values,key];
}
const supported=(name:string)=>/\.(xlsx|pdf|zip)$/i.test(name);
type Props={
  data:MeasurementReview; locked:boolean; retain:(files:File[],selection:ImportSelection)=>void;
  onPending:(b:boolean)=>void;
};
export function MeasurementSources({data,locked,retain,onPending}:Props) {
  const input=useRef<HTMLInputElement>(null);
  const scanRequest=useRef<AbortController | undefined>(undefined);
  const [files,setFiles]=useState<File[]>([]);
  const [inventory,setInventory]=useState<ReportInventory>();
  const [paths,setPaths]=useState<string[]>([]);
  const [ids,setIds]=useState<string[]>([]);
  const [error,setError]=useState('');
  const [busy,scan]=useState(false);
  const current=data.sources.filter(s=>s.current);
  const scanStatus=inventory && inventoryStatus(inventory);
  const candidates=inventory && scanStatus!=='failed' ?
    inventory.items.filter(i=>!!i.file_token && i.status==='candidate' && supported(i.name)) : [];
  const available=data.available.filter(source=>supported(source.file_name));
  const count=files.length+paths.length+ids.length;
  useLayoutEffect(()=>{onPending(count>0);},[count,onPending]);
  useEffect(()=>()=>scanRequest.current?.abort(),[]);
  async function inspect() {
    if (busy || locked) return;
    const next=new AbortController();
    scanRequest.current=next;
    setInventory(undefined);
    scan(true);
    setError('');
    try {
      const result=await getMeasurementInventory(data.project_id,next.signal);
      if (!next.signal.aborted) setInventory(result);
    } catch (e) {
      if (!next.signal.aborted) setError(e instanceof Error?e.message:'Cannot read the project folder.');
    } finally {if (!next.signal.aborted) scan(false);}
  }
  function read() {
    const items=candidates.filter(i=>paths.includes(i.relative_path)).map(i=>({
      relative_path:i.relative_path,file_token:i.file_token!,
    }));
    retain(files,{...(items.length?{root_token:inventory?.root_token ?? undefined,items}:{}),source_ids:ids});
  }
  return <div className="c6m-sources" onDragOver={e=>e.preventDefault()} onDrop={event=>{
    event.preventDefault();
    if (!locked) setFiles([...files,...Array.from(event.dataTransfer.files)]);
  }}>
    <ActionBar label="Measurement sources">
      <input ref={input} hidden type="file" aria-label="Measurement workbooks" accept=".xlsx,.pdf,.zip" multiple
        disabled={locked} onChange={e=>{
          setFiles([...files,...Array.from(e.target.files ?? [])]);
          e.target.value='';
        }}/>
      <ActionButton size="compact" icon="file" disabled={locked} onClick={()=>input.current?.click()}>Choose files</ActionButton>
      <ActionButton size="compact" icon="folder" disabled={locked || paths.length>0} busy={busy}
        onClick={inspect}>Scan project folder</ActionButton>
      <span>Drop XLSX, force PDF or Tools ZIP here</span>
      {count>0 && <>
        <span>Retain a copy and read all steps</span>
        <ActionButton size="compact" icon="tray-import" variant="primary" disabled={locked} onClick={read}>
          Import {count} {count===1?'file':'files'}
        </ActionButton>
        <ActionButton size="compact" icon="close" disabled={locked} onClick={()=>{
          setFiles([]);setIds([]);setPaths([]);
        }}>Clear</ActionButton>
      </>}
    </ActionBar>
    {!!files.length && <div className="c6m-list">{files.map((file,i)=><div key={i}>{file.name}
      <IconButton variant="quiet" icon="close" label={'Remove '+file.name} disabled={locked}
        onClick={()=>setFiles(files.filter((_,n)=>i!==n))}/></div>)}</div>}
    {error && <div className="c6-warning" role="alert">{error}</div>}
    {inventory && <details open>
      <summary>Project folder · {scanStatus==='complete' ? candidates.length+' supported files' :
        scanStatus==='failed' ? 'Scan failed. File count unknown.' : 'Scan incomplete. Total file count unknown.'}</summary>
      {scanStatus!=='complete' && <div role="alert" className="c6-warning">
        {inventory.reason && <div>{inventory.reason}</div>}
        {inventory.warnings.map((warning,i)=><div key={i}>{warning}</div>)}
        {inventory.items.filter(i=>i.status==='blocked' || i.status==='candidate' && !i.file_token).map(item=>
          <div key={item.relative_path}>{item.relative_path} · <span>{item.reason || 'Cannot verify this file.'}</span></div>)}
        <div>Check the project folder and scan again, or use Choose files.</div>
      </div>}
      <div className="c6m-list">{candidates.map(i=><label key={i.relative_path}>
        <input type="checkbox" disabled={locked || busy || !inventory.root_token}
          checked={paths.includes(i.relative_path)} onChange={()=>setPaths(toggle(paths,i.relative_path))}/>{i.relative_path}
      </label>)}</div>
    </details>}
    {available.length>0 && <details>
      <summary>Existing report sources · {available.length}</summary>
      <div className="c6m-list">{available.map(i=><label key={i.source_id}>
        <input type="checkbox" disabled={locked} checked={ids.includes(i.source_id)}
          onChange={()=>setIds(toggle(ids,i.source_id))}/>{i.file_name} · {i.role}
      </label>)}</div>
    </details>}
    {!!data.sources.length && <details>
      <summary><span>Retained sources · {data.sources.length}</span>
        {current.length===1 && <> · <span>Current · {current[0].name} · v{current[0].version}</span></>}
      </summary>
      <div className="c6m-list">{data.sources.map(source=><div key={source.id}>
        <strong>{source.name} · v{source.version}</strong> · {source.current?'Current':'Previous'} · SHA-256 {source.sha256}
        {!!source.aliases.length && <div>{source.aliases.join(' · ')}</div>}
        {source.warnings.map((warning,i)=><div className="c6-warning" key={i}>{warning}</div>)}
      </div>)}</div>
    </details>}
    {(!data.rows.length || files.some(f=>/\.zip$/i.test(f.name)) || data.sources.some(s=>/\.zip$/i.test(s.name))) &&
      <span className="c6-note">Import LLCR, CR, IR, DWV or force data, including Mechanical Summary and mechanical Tools ZIP files. Review other Tools packages in the full report.</span>}
  </div>;
}
