import {useEffect,useMemo,useReducer,useRef} from 'react';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {ReportChapter,ReportTableNote} from '../../api/reportChapters';
import {pendingPhotoPlan} from '../../api/sampleGallery';
import {runtimeLocalStorage as storage, runtimeSessionStorage as tab, storageNamespace} from '../../runtimeEnvironment';
import {clearPending, readPending, type PendingChapter} from './pendingChapter';

export type Draft = PendingChapter & {
  table?:boolean;
  notes?:{group_id?:string;matrix_id?:string;items:ReportTableNote[]};
  initial?:{description:string; date:string};
  headerSource?:string;
  invalid?:string;
  heldGroups?:number[];
};
export type Drafts=Record<string,Draft>;
type Snapshot={identity:string; entries:Drafts};
type StoredDraft=Snapshot & {earlier?:Snapshot[]};
export const notesKey=(chapter:string,group?:string)=>'notes:'+JSON.stringify([chapter,group]);
export const keyFor=(draft:Draft)=>draft.notes?notesKey(draft.chapter,draft.notes.group_id):draft.photoGroup?'photo:'+draft.photoGroup.id:'chapter:'+draft.chapter;
export function emptyDraft(state:ReportAuthoringState,chapter:ReportChapter):Draft {
  return {revision:state.revision,output:state.outputs.at(-1)!.output_id,chapter:chapter.id,
    title:chapter.title,liveWord:state.live?.status==='current',targetId:'',edits:{},methodCells:[],photos:[],missingPhotos:[]};
}
export const draftIdentity=(state:ReportAuthoringState)=>JSON.stringify([
  state.project_id,state.context.matrix_id,state.revision,state.outputs.at(-1)?.output_id,
  state.outputs.at(-1)?.base_source_id,state.outputs.at(-1)?.artifact?.sha256,state.live?.status,
]);
function serializable(draft:Draft) {
  return {...draft,photoPlan:draft.photoPlan && pendingPhotoPlan(draft.photoPlan),
    photos:draft.photos.filter(item=>!(item.photo instanceof File)),
    missingPhotos:[...draft.missingPhotos,...draft.photos.flatMap(item=>item.photo instanceof File?[item.photo.name]:[])]};
}
const conflict='Another window changed the report draft. Copy your changes before reloading the report.';
const failed='This browser cannot retain edits. Save the report or copy your changes before leaving.';

const draftKey=(project:string)=>'report-drafts:'+encodeURIComponent(project);

// A writer can go directly from one temporary backup to the next while
// still typing. Matching this envelope only permits waiting. No chapter
// text, identity or write authority is taken from the other window.
function peerBackup(state:ReportAuthoringState,through=state.revision) {
  try {
    const raw=storage.getItem(draftKey(state.project_id));
    if (raw===null) return 'clear';
    const stored:StoredDraft=JSON.parse(raw);
    if (stored.earlier?.length || !Object.keys(stored.entries).length) return 'conflict';
    if (stored.identity===draftIdentity(state)) return 'pending';
    const [project,matrix,version,output,source,hash,status]=JSON.parse(stored.identity);
    return project===state.project_id && matrix===(state.context.matrix_id ?? null) &&
      Number.isSafeInteger(version) && version>state.revision && version<=through &&
      source===(state.outputs.at(-1)?.base_source_id ?? null) && status===state.live?.status &&
      typeof output==='string' && output && typeof hash==='string' && hash ? 'pending' : 'conflict';
  } catch {return 'conflict';}
}

export function awaitingPeerInput(state:ReportAuthoringState) {
  return peerBackup(state)==='pending';
}

export function waitForChapterRelease(state:ReportAuthoringState,signal:AbortSignal,
    through=state.revision,deadline=performance.now()+15000) {
  const key=draftKey(state.project_id),namespace=storageNamespace(key);
  return new Promise<boolean>(resolve=>{
    const stop=()=>finish(false);
    const timeout=window.setTimeout(stop,Math.max(0,deadline-performance.now()));
    function finish(ok:boolean) {
      clearTimeout(timeout);
      signal.removeEventListener('abort',stop);
      window.removeEventListener('storage',check);
      resolve(ok);
    }
    function check(event?:StorageEvent) {
      if (event?.key && event.key!==namespace) return;
      if (signal.aborted || storageNamespace(key)!==namespace || performance.now()>=deadline) return stop();
      const backup=peerBackup(state,through);
      if (backup!=='pending') finish(backup==='clear');
    }
    signal.addEventListener('abort',stop);
    window.addEventListener('storage',check);
    check();
  });
}

// The in-memory copy keeps File objects across chapter and group switches. Never
// reuse a recovered output's revision, image position or authority in another report.
export class ReportDrafts {
  entries:Drafts={};
  problem='';
  private raw:string|null=null;
  private readonly key:string;
  private earlier:Snapshot[]=[];
  private legacy?:string;
  constructor(readonly state:ReportAuthoringState,private notify:()=>void) {
    this.key=draftKey(state.project_id);
    try {
      this.raw=storage.getItem(this.key);
      const stored:StoredDraft|null=this.raw && JSON.parse(this.raw);
      if (stored) {
        this.earlier=stored.earlier ?? [];
        if (stored.identity===draftIdentity(state)) {
          this.entries=stored.entries;
          const here=tab.getItem(this.key);
          // A reloaded tab may have been editing the same revision as a
          // different window. Keep both versions, never merge by timestamp.
          if (here && here!==this.raw && JSON.parse(here)?.identity===stored.identity) {
            this.entries=JSON.parse(here).entries;
            this.raw=here;
            this.problem=conflict;
          }
        }
        else if (Object.keys(stored.entries).length) {
          this.earlier.push({identity:stored.identity,entries:stored.entries});
        }
      }
      const old=readPending(state.project_id,state.outputs.at(-1)?.output_id,state.revision);
      if (old && !this.raw && old.revision===state.revision && old.output===state.outputs.at(-1)?.output_id &&
          !!old.liveWord===(state.live?.status==='current') && (!old.photoGroup || old.photoGroup.matrix===state.context.matrix_id)) {
        this.entries[keyFor(old)]=old;
        this.legacy=old.token;
      }
    } catch {this.problem=failed;}
  }
  get dirty(){return !!Object.keys(this.entries).length;}
  get stale(){return this.earlier.length?JSON.stringify(this.earlier):undefined;}
  get localFiles(){
    return Object.values(this.entries).some(d=>d.photos.some(p=>p.photo instanceof File) ||
      d.photoPlan?.groups.some(g=>g.photos.some(p=>p.file)));
  }
  chapter(id:string):Draft|undefined{return this.entries['chapter:'+id];}
  group(id:string):Draft|undefined{return this.entries['photo:'+id];}
  update=(draft:Draft,remove=false)=>{
    const key=keyFor(draft);
    if (remove && !this.entries[key]) return;
    this.entries={...this.entries,[key]:draft};
    if (remove) delete this.entries[key];
    this.persist();
  };
  check=()=>{
    try {
      if (readPending(this.state.project_id,undefined,-1)?.token!==this.legacy) {
        this.problem='Check unsaved chapter changes in another window before saving.';this.notify();return false;
      }
      if (storage.getItem(this.key)!==this.raw) {this.problem=conflict; this.notify(); return false;}
    } catch {this.problem=failed;this.notify();return false;}
    return true;
  };
  // A staged update must not import a different tab's still-local draft
  // into a freshly mounted editor. No writes or recovery actions here.
  canInstallPeer=()=>{
    if (this.dirty || this.problem || this.legacy || this.earlier.length || this.raw) return false;
    try {
      return !storage.getItem(this.key) && !tab.getItem(this.key) &&
        !readPending(this.state.project_id,undefined,-1);
    } catch {return false;}
  };
  watch=()=>{
    const listen=(event:StorageEvent)=>{
      if (event.key!==null && event.key!==storageNamespace(this.key)) return;
      // The result grid saves independently. Another tab's temporary chapter
      // backup cannot conflict with an empty local store. check() still guards
      // every local mutation, including the first edit while that backup exists.
      if (this.state.live?.structured_content && !this.raw && !this.dirty && !this.problem &&
          !this.legacy && !this.earlier.length) return;
      this.check();
    };
    window.addEventListener('storage',listen);
    return ()=>window.removeEventListener('storage',listen);
  };
  // One snapshot, including explicit clears, per editor transaction. A storage
  // failure leaves live input intact and the leave guard on.
  persist=()=>{
    try {
      // Keep older Word versions in the same atomic write, outside the entries
      // that preview or save may submit. A clean current version can still have history.
      const next=this.dirty || this.earlier.length?JSON.stringify({identity:draftIdentity(this.state),
        earlier:this.earlier.length?this.earlier:undefined,
        entries:Object.fromEntries(Object.entries(this.entries).map(([k,v])=>[k,serializable(v)]))}):null;
      try {
        if (next) tab.setItem(this.key,next);
        else tab.removeItem(this.key);
      } catch { /* The shared copy is independently verified below. */ }
      if (!this.check()) return;
      if (next===null) storage.removeItem(this.key);
      else storage.setItem(this.key,next);
      if (storage.getItem(this.key)!==next) throw new Error('Unable to verify stored draft');
      this.raw=next;
      this.problem='';
      if (this.legacy) {clearPending(this.state.project_id,this.legacy);this.legacy=undefined;}
    } catch {this.problem=failed;}
    this.notify();
  };
  discardEarlier=()=>{
    if (!this.check()) return;
    const previous=this.earlier;
    this.earlier=[];
    this.persist();
    if (this.problem) this.earlier=previous;
  };
  discard=()=>{
    if (!this.check()) throw new Error(this.problem);
    const previous=this.entries;
    this.entries={};
    this.persist();
    if (this.problem) {
      this.entries=previous;
      throw new Error(this.problem);
    }
    for (const entry of Object.values(previous)) {
      if (entry.purposeKey) tab.removeItem(entry.purposeKey);
    }
  };
  next?:ReportDrafts;
  advance(state:ReportAuthoringState,remaining:Drafts) {
    if (!this.check()) return false;
    const next=new ReportDrafts(state,this.notify);
    if (next.raw!==this.raw || next.problem) return false;
    this.next=next;
    next.entries=remaining;
    next.earlier=this.earlier;
    next.legacy=this.legacy;
    next.persist();
    return !next.problem;
  }
}

export function useReportDrafts(state:ReportAuthoringState) {
  const [,notify]=useReducer(n=>n+1,0);
  const identity=draftIdentity(state);
  const current=useRef<ReportDrafts|undefined>(undefined);
  const drafts=useMemo(()=>{
    const next=current.current?.next;
    return next && draftIdentity(next.state)===identity ? next : new ReportDrafts(state,notify);
  },[identity]);
  current.current=drafts;
  useEffect(drafts.watch,[drafts]);
  return drafts;
}
