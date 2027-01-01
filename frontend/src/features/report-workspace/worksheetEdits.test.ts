import '../../api/runtime.testHelpers';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import {ApiRequestError} from '../../api/client';
import {
  getWorksheetDrafts, retryWorksheetSnapshot, saveWorksheetDraft,
  type WorksheetDraft, type WorksheetWrite,
} from '../../api/resultsWorksheet';
import {rowKey, type Row, WorksheetEdits} from './worksheetEdits';

vi.mock('../../api/resultsWorksheet',()=>({
  getWorksheetDrafts:vi.fn(),saveWorksheetDraft:vi.fn(),
  retryWorksheetSnapshot:vi.fn(),
}));
const empty={project_id:'A',matrix_id:'M',review_token:'baseline',reason:'',editable:true,rows:[]};
const row=(i:number,group='Aa'):Row=>({
  group_id:group,row_id:'r'+i,step_token:String(i)+'(b)',basis:'none',base_result:'',base_comment:'',
  result:'Test '+i,comment:'',observation:'',observation_mode:'result',
});
const respond=(r:WorksheetWrite):WorksheetDraft=>({...r,version:r.expected_version+1,decision:null});
function store(rows:WorksheetDraft[]=[]) {
  const edits=new WorksheetEdits({...empty,rows});
  edits.subscribe(()=>{});
  return edits;
}
const next=(ms=500)=>vi.advanceTimersByTimeAsync(ms);
beforeEach(()=>{
  vi.useFakeTimers();
  vi.resetAllMocks();
  sessionStorage.clear();
  vi.mocked(saveWorksheetDraft).mockImplementation(async(_,r)=>respond(r));
  vi.mocked(getWorksheetDrafts).mockResolvedValue(empty);
});
afterEach(()=>{vi.useRealTimers();sessionStorage.clear();});

function parallelEditor(latest:WorksheetDraft,token='same-basis',current=false) {
  const initial={...row(1),observation:'Test 1',version:1,decision:null};
  const edits=new WorksheetEdits({...empty,merge_token:'same-basis',rows:[initial],current_execution:current});
  edits.subscribe(()=>{});
  vi.mocked(saveWorksheetDraft).mockRejectedValueOnce(new ApiRequestError('Newer edit',409,null));
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,merge_token:token,rows:[latest]});
  edits.editCell(initial,'result','New observation');
  return edits;
}

it.each(['saving','failed'])('recovers a same-text Result selection after a %s interruption for explicit retry',async stage=>{
  const original={...row(1),observation:'Test 1',version:1,decision:null};
  const current={...empty,rows:[original],current_execution:true};
  const edits=new WorksheetEdits(current);
  edits.subscribe(()=>{});
  const save=vi.mocked(saveWorksheetDraft);
  if (stage==='saving') save.mockImplementationOnce(()=>new Promise(()=>{}));
  else save.mockRejectedValueOnce(new Error('Connection lost'));
  edits.editCell(original,'result',original.result,{menu:true,resultSelected:true});
  await next();
  const key=rowKey(original);
  expect(edits.snapshot.get(key)?.status).toBe(stage);
  edits.stop();
  const reopened=new WorksheetEdits(current);
  reopened.subscribe(()=>{});
  await next();
  expect(save).toHaveBeenCalledOnce();
  expect(reopened.snapshot.get(key)?.status).toBe('failed');
  reopened.retry(key);
  await next();
  expect(save.mock.calls[1][1]).toMatchObject({expected_version:1,result:'Test 1',result_selected:true});
  expect(reopened.snapshot.get(key)?.status).toBeUndefined();
});

it('combines independent fields once against the rechecked draft without accepting a decision',async()=>{
  const remote={...row(1),observation:'Test 1',comment:'Pending',version:2,decision:null};
  const edits=parallelEditor(remote);
  await next();
  expect(saveWorksheetDraft).toHaveBeenCalledTimes(2);
  expect(vi.mocked(saveWorksheetDraft).mock.calls[1][1]).toMatchObject({
    result:'New observation',observation:'New observation',comment:'Pending',expected_version:2,merge_token:'same-basis',
  });
  expect(edits.snapshot.get(rowKey(remote))?.saved).toMatchObject({comment:'Pending',version:3,decision:null});
});

it.each(['M','next'])('preserves newer input in flight across a Matrix move to %s without reusing the new step key',async matrix=>{
  const edits=new WorksheetEdits({...empty,current_execution:true});
  const save=vi.mocked(saveWorksheetDraft).mockImplementation(async(_,request)=>{
    if (!request.expected_version) edits.change({...row(1),comment:'Pending'},'comment');
    return {...respond(request),matrix_id:matrix,step_token:'3',retargeted_request_id:request.request_id};
  });
  edits.subscribe(()=>{});
  edits.change(row(1),'result');
  await next(2000);
  expect(save).toHaveBeenCalledTimes(2);
  expect(save.mock.calls[1][1]).toMatchObject({expected_version:1,matrix_id:'M',step_token:'1(b)',comment:'Pending',comment_edited:true});
  expect(edits.matrixMoved).toBe(true);
  expect(edits.snapshot.size).toBe(1);
  expect(edits.snapshot.get(rowKey(row(1)))?.status).toBeUndefined();
});

it.each(['M','next'])('retains local input when Matrix %s replies to a different request',async matrix=>{
  const edits=new WorksheetEdits({...empty,current_execution:true});
  vi.mocked(saveWorksheetDraft).mockImplementation(async(_,request)=>({
    ...respond(request),matrix_id:matrix,step_token:'3',retargeted_request_id:'unexpected',
  }));
  edits.subscribe(()=>{});
  edits.change(row(1),'result');
  await next(2000);
  expect(edits.matrixMoved).toBe(false);
  expect(edits.snapshot.get(rowKey(row(1)))).toMatchObject({status:'failed',value:{result:'Test 1'}});
});

it('keeps both competing values and does not overwrite the other column on Keep my input',async()=>{
  const remote={...row(1),result:'Other',observation:'Other',comment:'Pending',version:2,decision:null};
  const edits=parallelEditor(remote);
  await next();
  expect(saveWorksheetDraft).toHaveBeenCalledOnce();
  expect(edits.snapshot.get(rowKey(remote))).toMatchObject({status:'conflict',latest:remote,value:{result:'New observation'}});
  edits.keepMine(rowKey(remote));
  await next();
  expect(edits.snapshot.get(rowKey(remote))?.saved).toMatchObject({result:'New observation',comment:'Pending',version:3});
});

it.each([false,true])('uses the saved result for a collision and keeps my independent comment (current %s)',async current=>{
  const remote={...row(1),result:'Other',observation:'Other',version:2,decision:null};
  const edits=parallelEditor(remote,'same-basis',current);
  const key=rowKey(remote);
  edits.editCell(edits.snapshot.get(key)!.value,'comment','Pending');
  await next();
  expect(saveWorksheetDraft).toHaveBeenCalledOnce();
  expect(edits.snapshot.get(key)?.status).toBe('conflict');
  edits.discard(key);
  await next();
  expect(edits.snapshot.get(key)?.saved).toMatchObject({result:'Other',comment:'Pending',version:3,decision:null});
  expect(vi.mocked(saveWorksheetDraft).mock.calls[1][1]).toMatchObject({merge_token:'same-basis',expected_version:2});
  if (current) expect(vi.mocked(saveWorksheetDraft).mock.calls[1][1]).toMatchObject({current_execution:true,comment_edited:true});
});

it('resolves a first-draft collision without clearing a comment entered in the other window',async()=>{
  const edits=new WorksheetEdits({...empty,merge_token:'same-basis'});
  edits.subscribe(()=>{});
  const remote={...row(1),result:'Other',observation:'Other',comment:'Pending',version:1,decision:null};
  vi.mocked(saveWorksheetDraft).mockRejectedValueOnce(new ApiRequestError('Newer edit',409,null));
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,merge_token:'same-basis',rows:[remote]});
  edits.editCell({...row(1),result:''},'result','Local');
  await next();
  expect(edits.snapshot.get(rowKey(remote))?.status).toBe('conflict');
  edits.keepMine(rowKey(remote));
  await next();
  expect(edits.snapshot.get(rowKey(remote))?.saved).toMatchObject({result:'Local',comment:'Pending',version:2});
});

it.each(['basis','decision','withdrawal','missing','clear'])('does not automatically merge across %s',async cause=>{
  const remote={...row(1),observation:'Test 1',comment:'Pending',version:2,decision:null};
  const edits=parallelEditor({...remote,
    ...(cause==='decision'?{decision:{outcome:'pass' as const,confirmed_by:'Leader',confirmed_at:'yesterday'}}:{}),
    ...(cause==='withdrawal'?{revocation:{confirmed_by:'Leader',confirmed_at:'yesterday',version:1}}:{}),
    ...(cause==='clear'?{result:'',observation:''}:{}),
  },cause==='basis'?'retest':cause==='missing'?'':'same-basis');
  await next();
  expect(saveWorksheetDraft).toHaveBeenCalledOnce();
  expect(edits.snapshot.get(rowKey(remote))?.status).toBe('conflict');
});

it('saves ten consecutive Result/Enter edits, including the full token and independent IDs',async()=>{
  const edits=store();
  for(let i=1;i<=10;i++) {
    const value=row(i); edits.change(value); edits.flush(rowKey(value));
    await next(300);
  }
  await next();
  const sent=vi.mocked(saveWorksheetDraft).mock.calls.map(([,request])=>request);
  expect(sent).toHaveLength(10);
  expect(sent.every(item=>item.current_execution)).toBe(true);
  expect(new Set(sent.map(item=>item.request_id)).size).toBe(10);
  expect(storeFromSaved(edits)).toEqual(sent.map(r=>[r.step_token,1,r.result,r.result]));
});

function storeFromSaved(edits:WorksheetEdits) {
  return [...edits.snapshot.values()].map(e=>[e.value.step_token,e.saved?.version,e.saved?.result,e.saved?.observation]);
}

it('persists a long series before typing stops and excludes ongoing IME input',async()=>{
  const edits=store(), composing=row(28);
  edits.compose(rowKey(composing),true);
  edits.change(composing);
  for(let i=1;i<=15;i++) {edits.change(row(i));await next(300);}
  expect(saveWorksheetDraft).toHaveBeenCalled();
  expect(vi.mocked(saveWorksheetDraft).mock.calls.some(([,r])=>r.row_id===composing.row_id)).toBe(false);
  edits.compose(rowKey(composing),false);
  await next();
  expect(edits.snapshot.get(rowKey(composing))!.saved?.version).toBe(1);
});

it('serializes slow writes, merges edits made while saving, and advances only acknowledged versions',async()=>{
  const edits=store();
  let release!:()=>void;
  vi.mocked(saveWorksheetDraft).mockImplementationOnce((_,r)=>new Promise(resolve=>{release=()=>resolve(respond(r));}));
  edits.change(row(1));edits.change(row(2));await next();
  edits.change({...row(1),result:'New value'});
  edits.change(row(3));await next(1000);
  expect(saveWorksheetDraft).toHaveBeenCalledOnce();
  release();await next();
  expect(saveWorksheetDraft).toHaveBeenCalledTimes(4);
  const requests=vi.mocked(saveWorksheetDraft).mock.calls.map(([,request])=>request);
  expect(requests).toContainEqual(expect.objectContaining({result:'New value',expected_version:1}));
  expect(edits.snapshot.get(rowKey(row(1)))!.saved?.result).toBe('New value');
});

it('keeps a separate observation even when Result changes, including a legacy draft without a mode',async()=>{
  const prior={...row(1),observation_mode:undefined,observation:'Actual',version:1,decision:null};
  const edits=store([prior]);
  edits.change({...edits.snapshot.get(rowKey(prior))!.value,result:'Rephrased'});
  const second={...row(2),observation_mode:'separate' as const,observation:'Other'};
  edits.change(second);
  await next();
  expect(storeFromSaved(edits)).toEqual([['1(b)',2,'Rephrased','Actual'],['2(b)',1,'Test 2','Other']]);
});

it('retries a failed portable snapshot separately even after remount without repeating the write',async()=>{
  const edits=store();
  edits.importSnapshot(true);
  expect(edits.snapshotFailed).toBe(true);
  const again=store();
  vi.mocked(retryWorksheetSnapshot).mockResolvedValue({snapshot_failed:false});
  expect(again.snapshotFailed).toBe(true);
  await again.retrySnapshot();await next();
  expect(again.snapshotFailed).toBe(false);
  expect(retryWorksheetSnapshot).toHaveBeenCalledExactlyOnceWith('A');
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it('never clears a newer mounted session’s unsent input when a late save finishes',async()=>{
  let release!:()=>void;
  vi.mocked(saveWorksheetDraft).mockImplementationOnce((_,r)=>new Promise(resolve=>{release=()=>resolve(respond(r));}));
  const previous=store();
  previous.change(row(1));previous.change(row(2));await next();
  previous.stop();
  const current=store();
  expect(current.snapshot.get(rowKey(row(1)))!.status).toBe('failed');
  current.change({...row(1),result:'Retain on reopen'});
  current.stop();
  release();await next();
  expect(store().snapshot.get(rowKey(row(1)))!.value.result).toBe('Retain on reopen');
  expect(saveWorksheetDraft).toHaveBeenCalledOnce();
});

it('lets the engineer recheck a renamed project without discarding pending manual input',async()=>{
  const edits=store();
  const updated={...empty,review_token:'updated',rows:[{...row(2),version:1,decision:null}]};
  vi.mocked(getWorksheetDrafts).mockResolvedValue(updated);
  vi.mocked(saveWorksheetDraft).mockRejectedValueOnce(new ApiRequestError('Project or Matrix changed.',409,null));
  edits.change(row(1));
  edits.change(row(2));
  await next();
  expect(edits.canRecheckInput).toBe(true);
  edits.stop();
  const reopened=new WorksheetEdits(updated);
  reopened.subscribe(()=>{});
  expect(reopened.snapshot.get(rowKey(row(1)))).toMatchObject({status:'failed',value:{result:'Test 1'}});
  expect(edits.snapshot.get(rowKey(row(2)))?.saved?.version).toBe(1);
  await next();
  expect(saveWorksheetDraft).toHaveBeenCalledTimes(2);
  reopened.retry(rowKey(row(1)));
  await next();
  expect(reopened.snapshot.get(rowKey(row(1)))?.saved?.result).toBe('Test 1');
  expect(reopened.snapshot.get(rowKey(row(2)))?.value.result).toBe('Test 2');
  expect(reopened.canRecheckInput).toBe(false);
});
