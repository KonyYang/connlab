import { usePurposeField } from './purposeSession';
import { useEffect, useRef, useState } from 'react';
import { searchable } from './purposeSearch';
import { findPurposeHistory, indexPurposeHistory, inspectPurposeHistory, type PurposeHistory } from '../../api/reportWording';

function problem(error:unknown) {
  return error instanceof Error ? error.message : 'Could not read historical reports.';
}

function merged(...batches:PurposeHistory[][]) {
  const entries = new Map<string,PurposeHistory>();
  for (const row of batches.flat()) if (!entries.has(row.id)) entries.set(row.id,row);
  return [...entries.values()];
}

type IndexPage = Awaited<ReturnType<typeof indexPurposeHistory>>;
export function usePurposeHistory(projectId:string, query:string, showIndex:boolean, selectedId?:string) {
  const [scanned,setScanned] = useState<PurposeHistory[]>([]);
  // Keep the chosen text from a file or a later page across navigation, never the file itself.
  const [retained,retain] = usePurposeField<PurposeHistory|undefined>('historySource',undefined);
  const [picked,setPicked] = useState(retained);
  const [page,setPage] = useState<IndexPage>();
  const [next,setNext] = useState<number>();
  const [retry,setRetry] = useState(0);
  const [busy,setBusy] = useState(false);
  const [loading,setLoading] = useState(true);
  const [indexing,setIndexing] = useState(false);
  const [scanError,setScanError] = useState('');
  const [indexError,setIndexError] = useState('');
  const [fileError,setFileError] = useState('');
  const fileRequest = useRef<AbortController | null>(null);
  useEffect(()=>()=>fileRequest.current?.abort(),[]);
  useEffect(()=>{
    const controller = new AbortController();
    const {signal} = controller;
    setLoading(true); setScanError('');
    findPurposeHistory(projectId,signal).then(items=>{
      if (!signal.aborted) setScanned(items);
    }).catch(error=>{if (!signal.aborted) setScanError(problem(error));})
      .finally(()=>{if (!signal.aborted) setLoading(false);});
    return ()=>controller.abort();
  },[projectId,retry]);

  // The library can include a large network share. Prioritize matching names
  // and read only one bounded batch until the operator requests another.
  useEffect(()=>{
    setNext(undefined); setPage(undefined); setIndexError(''); setIndexing(false);
  },[projectId,query,showIndex,retry]);
  useEffect(()=>{
    if (!showIndex) return;
    const controller = new AbortController();
    const {signal} = controller;
    setIndexing(true);
    const timer = window.setTimeout(()=>{
      indexPurposeHistory(projectId,searchable(query).slice(0,256),next ?? 0,signal).then(result=>{
        if (!signal.aborted) setPage(before=>next && before ? {...result,
          skipped:result.skipped+before.skipped,items:merged(before.items,result.items)} : result);
      }).catch(error=>{if (!signal.aborted) setIndexError(problem(error));})
        .finally(()=>{if (!signal.aborted) setIndexing(false);});
    },next ? 0 : 350);
    return ()=>{window.clearTimeout(timer);controller.abort();};
  },[projectId,query,showIndex,retry,next]);

  function cancelFile() {
    fileRequest.current?.abort();
    setBusy(false);setFileError('');
  }

  async function inspect(file:File) {
    fileRequest.current?.abort();
    const controller = new AbortController();
    fileRequest.current = controller;
    setFileError(''); setBusy(true);
    try {
      const source = await inspectPurposeHistory(projectId,file,controller.signal);
      if (controller.signal.aborted) return;
      setPicked(source);
      return source;
    } catch(error) {
      if (!controller.signal.aborted) setFileError(problem(error));
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  const items = merged(scanned,page?.items ?? [],picked ? [picked] : []);
  const active = items.find(item=>item.id===selectedId);
  useEffect(()=>{if (active) retain(active);},[active,retain]);
  return {
    items, inspect,cancelFile,busy,loading:loading || indexing,
    error:[...new Set([scanError,indexError].filter(Boolean))].join(' '),fileError,retry:()=>setRetry(n=>n+1),
    skipped:page?.skipped,more:page?.next_offset!=null && !indexing ? ()=>setNext(page.next_offset!) : undefined,
  };
}
