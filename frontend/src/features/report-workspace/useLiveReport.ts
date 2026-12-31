import {flushSync} from 'react-dom';
import type {PreviewInputs} from './previewInputs';
import {stageOtherChapter} from './chapterPeers';
import {awaitingPeerInput,waitForChapterRelease} from './reportDrafts';
import {readBeforeDiscard} from './verifiedRead';
import {reportAccess} from './reportAccess';
import {watchResultChanges} from '../../api/reportEvidenceChanges';
import {useCallback, useEffect, useRef, useState} from 'react';
import {getLiveStatus, liveReportAction, syncLiveReport, type ReportAuthoringState} from '../../api/reportAuthoring';
import {resumeSavedReportDraft} from '../../api/internalReport';
import {ApiRequestError} from '../../api/client';

type Notice = {message:string; syncFailed?:boolean};
const changed = 'The project report changed. Review your local edits before reloading Word content.';

// StrictMode may remount while discovery still holds the project lock.
type Entry = ReportAuthoringState & {beginError?:string; workingRecovery?:string};
const inFlight = new Map<string,Promise<Entry>>();
function canResume(state:ReportAuthoringState) {
  const live=state.live;
  return !!live && !live.structured_content && !reportAccess(live).locked &&
    Boolean(live.migration_required && live.has_retained || live.internal && live.content_migration_available);
}

function verifiedEditorVersion(state:ReportAuthoringState,projectId:string,minimumRevision:number) {
  return state.project_id===projectId && state.revision>=minimumRevision &&
    !!state.live?.structured_content && !!state.outputs.at(-1);
}

async function readOnEntry(projectId:string) {
  // An editor reopened just as a background draft commits can briefly meet
  // its own project lock. Only repeat this refused read, never a conversion.
  const delays=[150,350,700,1200];
  for (let attempt=0;;attempt++) {
    try {return await syncLiveReport(projectId);}
    catch (cause) {
      if (attempt>=delays.length || !(cause instanceof ApiRequestError) || cause.status!==409 ||
          (cause.detail!=='Project folder generation is already running.' &&
          (cause.detail as {code?:string}|null)?.code!=='project_registry_busy')) throw cause;
      await new Promise<void>(resolve=>window.setTimeout(resolve,delays[attempt]));
    }
  }
}
async function discover(projectId:string):Promise<Entry> {
  const state = await readOnEntry(projectId);
  if (canResume(state)) {
    try {
      const opened=await resumeSavedReportDraft(projectId,state.revision);
      if (!verifiedEditorVersion(opened,projectId,state.revision)) {
        throw new Error('Could not verify the saved project content. Try opening it again.');
      }
      if (opened.context.matrix_id!==state.context.matrix_id) {
        const current=await syncLiveReport(projectId);
        if (!verifiedEditorVersion(current,projectId,opened.revision)) {
          throw new Error('The Matrix changed while opening Report Editor. Retry opening the report.');
        }
        return current;
      }
      return opened;
    } catch (cause) {
      // Another window can finish the same conversion before this request.
      if (cause instanceof ApiRequestError && cause.status===409 &&
          (cause.detail as {code?:string}|null)?.code!=='saved_draft_unavailable') {
        try {
          const current=await syncLiveReport(projectId);
          if (verifiedEditorVersion(current,projectId,state.revision)) return current;
        } catch { /* Keep the first read and its recovery options. */ }
      }
      return {...state,workingRecovery:cause instanceof Error?cause.message:'The saved project content could not be opened.'};
    }
  }
  if (state.live?.internal!==undefined || state.live?.status !== 'new' || reportAccess(state.live).locked || state.live.legacy_source) return state;
  try {
    const prepared = await liveReportAction(projectId,'begin',state.revision);
    if (!prepared?.live) throw new Error('Unable to load the standard template.');
    return prepared;
  } catch (cause) {
    return {...state,beginError:cause instanceof Error ? cause.message : 'Check the standard template and retry.'};
  }
}
function syncOnce(projectId:string) {
  const pending=inFlight.get(projectId);
  if (pending) return pending;
  const request=discover(projectId).finally(() => inFlight.delete(projectId));
  inFlight.set(projectId,request);
  return request;
}

// Never install an asynchronous snapshot over a newer save or an edit begun during the read.
export function useLiveReport(projectId:string, busy:boolean, dirty:boolean, discardPending?:()=>void, review?:import('./LocalEdits').LocalReview,
    inputs?:PreviewInputs,onlySheet=false) {
  const [state,setState] = useState<Entry | null>(null);
  const [notice,setNotice] = useState<Notice>();
  const [advisory,setAdvisory] = useState<string>();
  const [loading,setLoading] = useState(true);
  const [reset,setReset] = useState(0);
  const [resultEpoch,setResultEpoch] = useState(0);
  const draftListener=useRef<(()=>void)|undefined>(undefined);
  const [verified,setVerified]=useState<Awaited<ReturnType<typeof readBeforeDiscard>>>();
  const [external,setExternal] = useState<Notice>();
  const [peer,setPeer]=useState<number>();
  const peerRevision=useRef<number>(undefined);
  const sheetOnly=useRef(onlySheet);
  sheetOnly.current=onlySheet;
  const current = useRef({busy,dirty,request:0,epoch:0,revision:-1,active:false,pending:false,live:undefined as ReportAuthoringState["live"]});
  const local=useRef(review);
  local.current=review;
  const guard = current.current;
  const installed=useRef(state);
  installed.current=state;
  guard.busy = busy;
  guard.dirty = dirty;

  useEffect(()=>watchResultChanges(projectId,()=>{
    if (guard.busy || guard.dirty) {
      setExternal({message:'Results changed in another window. Your input is retained. Copy unsaved edits before reloading.'});
    } else {
      setResultEpoch(value=>value+1);
    }
  },false,undefined,()=>{
    if (!draftListener.current && !(inputs?.independentText && guard.live?.structured_content)) return false;
    // A draft notice invalidates the output but is not a report replacement.
    // Let the mounted row queue settle competing inputs before refreshing.
    draftListener.current?.();
    setState(previous=>previous?.live?.generated_current
      ?{...previous,live:{...previous.live,generated_current:false}}:previous);
    return true;
  },revision=>{
    if (!guard.live?.structured_content || !inputs?.worksheet || !sheetOnly.current) return false;
    if (revision<=Math.max(guard.revision,peerRevision.current ?? -1)) return true;
    if (!inputs.worksheet().peer) return false;
    peerRevision.current=revision;
    setPeer(revision);
    return true;
  }),[guard,projectId,inputs]);

  useEffect(()=>{
    // Only the mount following the verified read may use this snapshot.
    if (verified) setVerified(undefined);
  },[verified]);

  const accept = useCallback((next:ReportAuthoringState) => {
    if (!guard.active || next.project_id !== projectId || next.revision < guard.revision) return;
    guard.epoch++;
    guard.revision = next.revision;
    guard.live = next.live;
    setAdvisory(undefined);
    setVerified(previous=>previous?.state===next?previous:undefined);
    setState(next);
    setNotice(undefined);
  },[guard,projectId]);

  // Only a committed, independent report edit may advance the worksheet.
  // A notification is never an authority to discard a draft. Wait for the
  // active row queue and restore the exact selection at the time of install.
  useEffect(()=>{
    if (!peer || !state) return;
    const completed=()=>{peerRevision.current=undefined;setPeer(undefined);};
    const fail=()=>{
      completed();
      setExternal({message:'Another window saved the report. Review your local edits before reloading.'});
    };
    if (external || notice || state.revision>=peer) {completed();return;}
    if (!onlySheet || !inputs?.worksheet) {fail();return;}
    if (busy) return;
    const current=inputs.worksheet().peer;
    if (!current?.edits.canRefreshRows) {fail();return;}
    const stop=new AbortController();
    const epoch=guard.epoch;
    const valid=()=>!stop.signal.aborted && guard.active && !guard.busy && guard.epoch===epoch &&
      sheetOnly.current && peerRevision.current===peer;
    const refresh=async()=>{
      const deadline=performance.now()+15000;
      while (valid() && await waitForChapterRelease(state,stop.signal,peer,deadline)) {
        if (!valid()) return;
        const next=await readOnEntry(projectId);
        if (!valid()) return;
        const stage=await stageOtherChapter(state,next,peer);
        // An edit started during the read. Wait only for a backup of this
        // exact verified revision, then get fresh facts within the same budget.
        if (!stage || !valid() || !awaitingPeerInput(next)) return stage;
      }
    };
    void refresh().then(stage=>{
      if (!valid()) return;
      const latest=inputs.worksheet?.().peer;
      const snapshot=latest && latest.edits===current.edits && stage?.(latest);
      if (!snapshot) {fail();return;}
      flushSync(()=>{
        completed();
        setVerified(snapshot);
        setReset(value=>value+1);
        accept(snapshot.state);
      });
    }).catch(()=>{if (valid()) fail();});
    return ()=>stop.abort();
  },[peer,state,onlySheet,inputs,busy,external,notice,guard,projectId,accept]);

  const check = useCallback(async (mode:'entry'|'focus'|'poll'|'reload') => {
    const explicit = mode === 'reload';
    if (!guard.active || (mode !== 'entry' && !explicit && guard.busy) || (guard.pending && !explicit)) return;
    const reviewed=local.current;
    if (explicit && guard.dirty) {
      const titles=reviewed?.items.map(item=>item.title).join('\n');
      const question='Discard unsaved changes and load the latest project report?';
      const equipment=reviewed?.equipment ? '\nSaved equipment drafts are kept separately. Review earlier IDs before use.' : '';
      if (!window.confirm(titles ? question+'\n\n'+titles+'\n\nSaved worksheet drafts are kept separately.'+equipment : question)) return;
    }
    const epoch = guard.epoch;
    const request = ++guard.request;
    const valid = () => guard.active && request === guard.request && epoch === guard.epoch && (mode === 'entry' || explicit || !guard.busy);
    guard.pending = true;
    if (explicit) setLoading(true);
    let syncing = false;
    try {
      if (mode === 'poll' || mode === 'focus') {
        const status = await getLiveStatus(projectId);
        if (!valid()) return;
        const different = status.revision !== guard.revision || status.status === 'changed'
          || status.status !== guard.live?.status
          || (status.protected !== undefined && status.protected !== guard.live?.protected)
          || (status.issued !== undefined && status.issued !== guard.live?.issued)
          || (status.can_revise !== undefined && status.can_revise !== guard.live?.can_revise)
          || (status.protection_reason !== undefined && status.protection_reason !== guard.live?.protection_reason)
          || (status.status === 'preparing' && (status.can_create !== guard.live?.can_create ||
            !!status.replacement_pending !== !!guard.live?.replacement_pending ||
            !!status.replacement_changed !== !!guard.live?.replacement_changed ||
            (status.creation_replace_sha256 || '') !== (guard.live?.creation_replace_sha256 || '') ||
            (status.creation_review || '') !== (guard.live?.creation_review || '')))
          || (status.file_name !== undefined && status.file_name !== guard.live?.file_name);
        if (status.status === 'current' || status.status === 'preparing') setAdvisory(status.message);
        if (!different && !!guard.live?.busy!==!!status.busy && guard.live) {
          const live={...guard.live,busy:status.busy};
          guard.live=live;
          setState(previous=>previous && {...previous,live});
        }
        if (guard.dirty) {
          if (different && status.status==='preparing' && guard.live?.status==='preparing' &&
              status.revision===guard.revision && !status.protected && !status.issued) {
            const live={...guard.live,...status,status:'preparing' as const,creation_review:status.creation_review,
              creation_replace_sha256:status.creation_replace_sha256,
              replacement_pending:status.replacement_pending,replacement_changed:status.replacement_changed};
            guard.live=live;
            setState(previous=>previous && {...previous,live});
            setNotice(undefined);
            return;
          }
          if (different) setNotice({message:status.status === 'changed' ? changed : status.message || changed});
          else if (status.status === 'blocked') setNotice({message:status.message});
          else setNotice(undefined);
          return;
        }
        if (mode === 'poll' && !different && (['current','preparing'].includes(status.status) || status.message === guard.live?.message)) {
          setNotice(undefined);
          return;
        }
      }
      syncing = true;
      const next = await syncOnce(projectId);
      if (!valid()) return;
      if (!next.live || next.project_id !== projectId) throw new Error('Unable to verify the current report. Retry after checking the project folder.');
      if (guard.dirty && (!explicit || ['blocked','changed'].includes(next.live.status))) {
        if (next.revision === guard.revision && ['current','preparing'].includes(next.live.status) && !reportAccess(next.live).locked) {
          setAdvisory(next.live.message);
          return;
        }
        setNotice({message:next.live.message || changed});
        return;
      }
      if (explicit && guard.dirty) {
        const before=installed.current;
        if (!before) throw new Error('Review the report before reloading.');
        const snapshot=await readBeforeDiscard(before,next,reviewed);
        if (!valid()) return;
        if (reviewed && (reviewed.entries!==local.current?.entries || reviewed.change!==local.current?.change ||
            reviewed.equipment!==local.current?.equipment)) {
          throw new Error('Your edits changed during reload. Review them and try again.');
        }
        if (before!==installed.current) throw new Error('The report changed during reload. Try again.');
        discardPending?.();
        setVerified(snapshot);
        setReset(value => value+1);
      }
      if (explicit) {
        setExternal(undefined);
        setResultEpoch(value=>value+1);
      }
      accept(next);
    } catch (cause) {
      if (valid()) setNotice({message:cause instanceof Error ? cause.message : 'Unable to check the report. Check the project folder and retry.',syncFailed:syncing});
    } finally {
      if (request === guard.request) {
        if (mode === 'entry' || explicit) setLoading(false);
        guard.pending = false;
      }
    }
  },[accept,guard,projectId,discardPending]);

  useEffect(() => {
    guard.active = true;
    void check('entry');
    return () => {
      guard.active = false; guard.epoch++; guard.pending = false;
    };
  },[check,guard]);

  // Only an older service without internal-report support needs Word discovery.
  // Internal changes are guarded by revision and by the project subscription.
  const legacyWatcher=!!state?.live && state.live.internal===undefined && !state.live.migration_required;
  useEffect(() => {
    if (!legacyWatcher) return;
    const focus = () => { if (!document.hidden) void check('focus'); };
    const timer = window.setInterval(() => { if (!document.hidden && guard.revision >= 0) void check('poll'); },5000);
    window.addEventListener('focus',focus);
    document.addEventListener('visibilitychange',focus);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('focus',focus);
      document.removeEventListener('visibilitychange',focus);
    };
  },[legacyWatcher,check,guard]);
  return {state,verified,readingPeer:!!peer,notice:notice?.syncFailed?notice:external ?? notice,advisory,loading,reset,resultEpoch,accept,draftListener,reload:() => void check('reload')};
}
