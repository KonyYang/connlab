import '../../api/runtime.testHelpers';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import {ApiRequestError} from '../../api/client';
import {
  confirmWorksheetResult, getWorksheetDrafts, retryWorksheetSnapshot, saveWorksheetDraft, submitWorksheetBatch,
  type WorksheetBatch, type WorksheetBatchResult, type WorksheetDraft, type WorksheetWrite,
} from '../../api/resultsWorksheet';
import {rowKey, type Row, WorksheetEdits} from './worksheetEdits';

vi.mock('../../api/resultsWorksheet',()=>({
  getWorksheetDrafts:vi.fn(),confirmWorksheetResult:vi.fn(),saveWorksheetDraft:vi.fn(),
  submitWorksheetBatch:vi.fn(),retryWorksheetSnapshot:vi.fn(),
}));
const empty={project_id:'A',matrix_id:'M',review_token:'baseline',reason:'',editable:true,rows:[]};
const row=(i:number,group='Aa'):Row=>({
  group_id:group,row_id:'r'+i,step_token:String(i)+'(b)',basis:'none',base_result:'',base_comment:'',
  result:'Test '+i,comment:'',observation:'',observation_mode:'result',
});
const suggestion=(i:number)=>({...row(i),result:'No damage',observation:'No damage',comment:'Pass'});
const respond=(r:WorksheetWrite):WorksheetDraft=>({...r,version:r.expected_version+1,decision:null});
function reply(request:WorksheetBatch):WorksheetBatchResult {
  const {batch_id,action}=request;
  return {
    batch_id,snapshot_failed:false,skipped:[],
    rows:request.rows.map(r=>({
      ...respond(r),batch_id,
      ...action==='suggest'?{suggestion_id:batch_id}:{},
      ...action==='confirm' || action==='accept'?{decision:{outcome:'pass' as const,confirmed_at:'2026-12-16',confirmed_by:request.confirmed_by!}}:{},
      ...action==='remove'?{observation:'',result:'',comment:''}:{},
    })),
  };
}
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
  vi.mocked(submitWorksheetBatch).mockImplementation(async(_,request)=>reply(request));
  vi.mocked(getWorksheetDrafts).mockResolvedValue(empty);
});
afterEach(()=>{vi.useRealTimers();sessionStorage.clear();});

function parallelEditor(latest:WorksheetDraft,token='same-basis',current=false) {
  const initial={...row(1),observation:'Test 1',version:1,decision:null};
  const edits=new WorksheetEdits({...empty,merge_token:'same-basis',rows:[initial],current_execution:current},current);
  edits.subscribe(()=>{});
  vi.mocked(saveWorksheetDraft).mockRejectedValueOnce(new ApiRequestError('Newer edit',409,null));
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,merge_token:token,rows:[latest]});
  edits.editCell(initial,'result','New observation');
  return edits;
}

it.each(['saving','failed'])('recovers a same-text Result selection after a %s interruption for explicit retry',async stage=>{
  const original={...row(1),observation:'Test 1',version:1,decision:null};
  const current={...empty,rows:[original],current_execution:true};
  const edits=new WorksheetEdits(current,true);
  edits.subscribe(()=>{});
  const save=vi.mocked(saveWorksheetDraft);
  if (stage==='saving') save.mockImplementationOnce(()=>new Promise(()=>{}));
  else save.mockRejectedValueOnce(new Error('Connection lost'));
  edits.editCell(original,'result',original.result,{menu:true,resultSelected:true});
  await next();
  const key=rowKey(original);
  expect(edits.snapshot.get(key)?.status).toBe(stage);
  edits.stop();
  const reopened=new WorksheetEdits(current,true);
  reopened.subscribe(()=>{});
  await next();
  expect(save).toHaveBeenCalledOnce();
  expect(reopened.snapshot.get(key)?.status).toBe('failed');
  reopened.retry(key);
  await next();
  expect(save.mock.calls[1][1]).toMatchObject({expected_version:1,result:'Test 1',result_selected:true});
  expect(reopened.snapshot.get(key)?.status).toBeUndefined();
  expect(confirmWorksheetResult).not.toHaveBeenCalled();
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
  expect(confirmWorksheetResult).not.toHaveBeenCalled();
});

it.each(['M','next'])('preserves newer input in flight across a Matrix move to %s without reusing the new step key',async matrix=>{
  const edits=new WorksheetEdits({...empty,current_execution:true},true);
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
  const edits=new WorksheetEdits({...empty,current_execution:true},true);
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
  expect(confirmWorksheetResult).not.toHaveBeenCalled();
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

it('binds Undo to successful rows and retries a partial receipt with identical request IDs',async()=>{
  const edits=store();
  const api=vi.mocked(submitWorksheetBatch);
  api.mockImplementationOnce(async(_,request)=>{
    const response=reply(request);
    response.skipped.push({...response.rows.pop()!,reason:'Newer version'});
    return response;
  });
  await edits.batch('accept',[suggestion(1),suggestion(2),suggestion(3)],'Lee',true);
  const last=edits.undoable('Aa','Lee',edits.snapshot)!;
  expect(last.rows.map(r=>r.step_token)).toEqual(['1(b)','2(b)']);
  expect(edits.undoable('Ab','Lee',edits.snapshot)).toBeUndefined();
  expect(edits.undoable('Aa','Another',edits.snapshot)).toBeUndefined();
  api.mockImplementation(async(_,request)=>{
    const response=reply(request);
    response.rows=response.rows.map(r=>({...r,result:'',comment:'',observation:'',
      undo_of:last.id,undone_by:'Lee',undone_at:'2026-12-19'}));
    if (api.mock.calls.length===2) response.rows.pop();
    return response;
  });
  await edits.undo(last,edits.snapshot);
  expect(edits.batchRetryable).toBe(true);
  expect(edits.snapshot.get(rowKey(row(1)))?.saved?.decision?.outcome).toBe('pass');
  await edits.retryBatch();
  expect(api.mock.calls[1][1]).toEqual(api.mock.calls[2][1]);
  expect(api.mock.calls[1][1].rows).toHaveLength(2);
  expect(edits.batchIssue).toBe('');
  expect(edits.snapshot.get(rowKey(row(1)))?.saved?.decision).toBeNull();
  expect(edits.undoable('Aa','Lee',edits.snapshot)).toBeUndefined();
});

it('requires a fresh review after a stale Undo and will not publish the displayed batch',async()=>{
  const edits=store();
  const api=vi.mocked(submitWorksheetBatch);
  api.mockImplementationOnce(async(_,request)=>reply(request))
    .mockRejectedValueOnce(new ApiRequestError('Word changed',409,null));
  await edits.batch('accept',[suggestion(1)],'Lee');
  const last=edits.undoable('Aa','Lee',edits.snapshot)!;
  await edits.undo(last,edits.snapshot);
  expect(edits.batchIssue).toContain('Word changed');
  expect(edits.beginApply(edits.snapshot)).toBe(false);
  await edits.undo(last,edits.snapshot);
  expect(api).toHaveBeenCalledTimes(2);
  expect(edits.undoable('Aa','Lee',edits.snapshot)).toBeUndefined();
});

it.each(['verified','wrong leader','wrong version','no receipt','changed Word','changed observation','unsigned','unwritten'])(
  'validates renumbered revocation replies with separate observation · %s',async scenario=>{
    const previous:WorksheetDraft={...row(1),basis:'word',result:'See Figure 1',comment:'Accept. Figure 2',
      base_result:'See Figure 2',base_comment:'Accept. Figure 3',version:2,
      observation_mode:'separate',observation:'Observed condition',
      word_state:scenario==='unwritten'?'ready':'written',
      decision:scenario==='unsigned'?null:{outcome:'pass',confirmed_by:'Original',confirmed_at:'2026-12-16'}};
    const edits=store([previous]);
    vi.mocked(submitWorksheetBatch).mockImplementationOnce(async(_,request)=>{
      const result=reply(request);
      result.rows[0]={...result.rows[0],result:scenario==='changed Word'?'See Figure 8':previous.base_result,
        comment:previous.base_comment,observation:scenario==='changed observation'?'Other':previous.observation,
        revocation:scenario==='no receipt'?undefined:{confirmed_by:scenario==='wrong leader'?'Other':'Current',
          confirmed_at:'2026-12-18',version:scenario==='wrong version'?1:2}};
      return result;
    });
    await edits.batch('revoke',[previous],'Current');
    const saved=edits.snapshot.get(rowKey(previous))?.saved;
    if (scenario==='verified') {
      expect(edits.batchIssue).toBe('');
      expect(saved).toMatchObject({decision:null,version:3,result:previous.base_result,
        comment:previous.base_comment,observation:previous.observation});
    } else {
      expect(edits.batchIssue).toMatch(/does not match/);
      expect(saved).toEqual(previous);
    }
  });

it('shares one idle window across ten consecutive Result/Enter edits, including the full token and independent IDs',async()=>{
  const edits=store();
  for(let i=1;i<=10;i++) {
    const value=row(i); edits.change(value); edits.flush(rowKey(value));
    await next(300);
  }
  await next();
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(submitWorksheetBatch).toHaveBeenCalledOnce();
  const request=vi.mocked(submitWorksheetBatch).mock.calls[0][1];
  expect(request.action).toBe('save');
  expect(request.review_token).toBe(empty.review_token);
  expect(request.rows).toHaveLength(10);
  expect(new Set(request.rows.map(r=>r.request_id)).size).toBe(10);
  expect(storeFromSaved(edits)).toEqual(request.rows.map(r=>[r.step_token,1,r.result,r.result]));
});

function storeFromSaved(edits:WorksheetEdits) {
  return [...edits.snapshot.values()].map(e=>[e.value.step_token,e.saved?.version,e.saved?.result,e.saved?.observation]);
}

it('persists a long series before typing stops and excludes ongoing IME input',async()=>{
  const edits=store(), composing=row(28);
  edits.compose(rowKey(composing),true);
  edits.change(composing);
  for(let i=1;i<=15;i++) {edits.change(row(i));await next(300);}
  expect(submitWorksheetBatch).toHaveBeenCalledOnce();
  expect(vi.mocked(submitWorksheetBatch).mock.calls[0][1].rows.some(r=>r.row_id===composing.row_id)).toBe(false);
  edits.compose(rowKey(composing),false);
  await next();
  expect(edits.snapshot.get(rowKey(composing))!.saved?.version).toBe(1);
});

it('serializes slow writes, merges edits made while saving, and advances only acknowledged versions',async()=>{
  const edits=store();
  let release!:()=>void;
  vi.mocked(submitWorksheetBatch).mockImplementationOnce((_,r)=>new Promise(resolve=>{release=()=>resolve(reply(r));}));
  edits.change(row(1));edits.change(row(2));await next();
  edits.change({...row(1),result:'New value'});
  edits.change(row(3));await next(1000);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(submitWorksheetBatch).toHaveBeenCalledOnce();
  release();await next();
  expect(submitWorksheetBatch).toHaveBeenCalledTimes(2);
  const request=vi.mocked(submitWorksheetBatch).mock.calls[1][1];
  expect(request.rows).toHaveLength(2);
  expect(request.rows).toContainEqual(expect.objectContaining({result:'New value',expected_version:1}));
  expect(edits.snapshot.get(rowKey(row(1)))!.saved?.result).toBe('New value');
});

it('withdraws only a definitively rejected shortcut in a partial autosave',async()=>{
  const edits=store();
  const reason='Testing or review changed. Refresh this step before using the suggestion.';
  vi.mocked(getWorksheetDrafts).mockResolvedValue(empty);
  vi.mocked(submitWorksheetBatch).mockImplementationOnce(async(_,r)=>({
    ...reply(r),rows:reply(r).rows.slice(1),skipped:[{...r.rows[0],reason}],
  }));
  edits.change(suggestion(1),'comment',{field:'comment',revision:5,management_revision:1,scope:'g',review_token:'baseline'});
  edits.change(row(2));await next();
  expect(edits.snapshot.get(rowKey(row(1)))).toMatchObject({
    status:'conflict',correctable:true,value:{result:'No damage',comment:''},quick:{field:'result'},message:reason,
  });
  expect(edits.snapshot.get(rowKey(row(2)))!.saved?.version).toBe(1);
  const kept=edits.snapshot.get(rowKey(row(1)))!.value;
  edits.editCell(kept,'comment','Pending');
  await next();
  const manual=vi.mocked(saveWorksheetDraft).mock.calls[0][1];
  expect(manual).toMatchObject({result:'No damage',comment:'Pending',expected_version:0});
  expect(manual.quick_fill).toBeUndefined();
});

it('keeps the typed value alongside a newer version on a partial conflict while saving independent rows',async()=>{
  const edits=store();
  const latest={...row(1),version:2,result:'Later',observation:'Later',decision:null};
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,rows:[latest]});
  vi.mocked(submitWorksheetBatch).mockImplementationOnce(async(_,r)=>({
    ...reply(r),rows:reply(r).rows.slice(1),skipped:[{...r.rows[0],reason:'Already changed'}],
  }));
  edits.change(row(1));edits.change(row(2));await next();
  expect(edits.snapshot.get(rowKey(row(1)))).toMatchObject({status:'conflict',latest,value:{result:'Test 1'}});
  expect(edits.snapshot.get(rowKey(row(2)))!.saved?.version).toBe(1);
  edits.discard(rowKey(row(1)));
  expect(edits.snapshot.get(rowKey(row(1)))!.value.result).toBe('Later');
  expect(submitWorksheetBatch).toHaveBeenCalledOnce();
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

it('submits only one reviewed scope and preserves separate versions for fill, exclusion and confirmation',async()=>{
  const edits=store();
  const groupB={...suggestion(1),group_id:'B'};
  const fill=edits.batch('suggest',[suggestion(1),groupB]);
  void edits.batch('suggest',[suggestion(2)]);
  edits.change(row(3));
  expect(edits.batchBusy).toBe(true);
  await fill;
  expect(edits.snapshot.size).toBe(2);
  expect(edits.snapshot.get(rowKey(groupB))!.saved?.suggestion_id).toBe(edits.lastBatch!.batch_id);
  await edits.batch('remove',[groupB]);
  await edits.batch('confirm',[suggestion(1)],'Current leader');
  expect(submitWorksheetBatch).toHaveBeenCalledTimes(3);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(edits.snapshot.get(rowKey(groupB))!.saved).toMatchObject({version:2,result:'',decision:null});
  expect(edits.snapshot.get(rowKey(row(1)))!.saved).toMatchObject({version:2,decision:{confirmed_by:'Current leader'}});
});

it('preserves the exact confirmation on a lost response and blocks all new edits until retry or recheck',async()=>{
  const edits=store();
  await edits.batch('suggest',[suggestion(1)]);
  vi.mocked(submitWorksheetBatch).mockRejectedValueOnce(new Error('Disconnected'));
  await edits.batch('confirm',[suggestion(1)],'Current leader');
  expect(edits.batchRetryable).toBe(true);
  edits.change(row(2));
  void edits.batch('remove',[suggestion(1)]);
  expect(edits.snapshot.size).toBe(1);
  await edits.retryBatch();await next();
  expect(vi.mocked(submitWorksheetBatch).mock.calls[2]).toEqual(vi.mocked(submitWorksheetBatch).mock.calls[1]);
  expect(edits.batchRetryable).toBe(false);
  expect(edits.snapshot.get(rowKey(row(1)))!.saved?.decision?.outcome).toBe('pass');
});

it('does not apply partial or misidentified responses when a batch acknowledgement is invalid',async()=>{
  const edits=store();
  vi.mocked(submitWorksheetBatch).mockImplementationOnce(async(_,r)=>({...reply(r),rows:reply(r).rows.slice(0,1)}));
  await edits.batch('suggest',[suggestion(1),suggestion(2)]);
  expect(edits.batchRetryable).toBe(true);
  expect(edits.snapshot.size).toBe(0);
});

it('prevents bulk edits while a draft is pending or has failed and never silently retries a rejected confirmation',async()=>{
  const edits=store();
  vi.mocked(saveWorksheetDraft).mockRejectedValueOnce(new Error('Offline'));
  edits.change(row(1));
  await edits.batch('suggest',[suggestion(2)]);
  await next();
  await edits.batch('suggest',[suggestion(2)]);
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
  edits.retry(rowKey(row(1)));await next();
  vi.mocked(submitWorksheetBatch).mockRejectedValueOnce(new ApiRequestError('Leader changed',409,null));
  await edits.batch('suggest',[suggestion(2)]);
  expect(edits.batchRetryable).toBe(false);
  expect(edits.batchIssue).toMatch(/Leader changed/);
});

it('retries a failed portable snapshot separately even after remount without repeating the write',async()=>{
  const edits=store();
  vi.mocked(submitWorksheetBatch).mockImplementationOnce(async(_,r)=>({...reply(r),snapshot_failed:true}));
  await edits.batch('suggest',[suggestion(1)]);
  expect(edits.snapshotFailed).toBe(true);
  const again=store([edits.snapshot.get(rowKey(row(1)))!.saved!]);
  vi.mocked(retryWorksheetSnapshot).mockResolvedValue({snapshot_failed:false});
  expect(again.snapshotFailed).toBe(true);
  await again.retrySnapshot();await next();
  expect(again.snapshotFailed).toBe(false);
  expect(retryWorksheetSnapshot).toHaveBeenCalledExactlyOnceWith('A');
  expect(submitWorksheetBatch).toHaveBeenCalledOnce();
  expect(confirmWorksheetResult).not.toHaveBeenCalled();
});

it('drops only a generated Pass on the first material edit and preserves a manually selected Word original',async()=>{
  const edits=store();
  await edits.batch('suggest',[suggestion(1),suggestion(2)]);
  const changed={...suggestion(1),result:'Crack'};
  edits.change(changed);
  expect(edits.snapshot.get(rowKey(changed))!.value.comment).toBe('');
  edits.change({...changed,comment:'Fail'});
  edits.change({...changed,result:'Crack on latch',comment:'Fail'});
  const word={...suggestion(2),result:'Manual report',observation_mode:undefined,observation:'',
    basis:'new Word',base_result:'Manual report',base_comment:'Pass'};
  edits.change(word);
  expect(edits.snapshot.get(rowKey(changed))!.value.comment).toBe('Fail');
  expect(edits.snapshot.get(rowKey(word))!.value.comment).toBe('Pass');
  await next();
  for (const entry of edits.snapshot.values()) {
    expect(entry.saved).not.toHaveProperty('suggestion_id');
    expect(entry.saved!.decision).toBeNull();
  }
});

it('retries a lost multi-row autosave using one identical payload with no extra revisions',async()=>{
  const edits=store();
  vi.mocked(submitWorksheetBatch).mockRejectedValueOnce(new Error('Response lost'));
  edits.change(row(1));edits.change(row(2));await next();
  expect(edits.snapshot.get(rowKey(row(1)))!.status).toBe('failed');
  edits.retry(rowKey(row(1)));edits.retry(rowKey(row(2)));await next();
  expect(submitWorksheetBatch).toHaveBeenCalledTimes(2);
  expect(vi.mocked(submitWorksheetBatch).mock.calls[0]).toEqual(vi.mocked(submitWorksheetBatch).mock.calls[1]);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  for (const entry of edits.snapshot.values()) expect(entry.saved!.version).toBe(1);
});

it('applies only returned accepted signatures and surfaces a changed row on the independent review path',async()=>{
  const edits=store();
  await edits.batch('suggest',[suggestion(1),suggestion(2)]);
  const manual={...row(1),observation:'Test 1',version:2,decision:null};
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,rows:[manual]});
  vi.mocked(submitWorksheetBatch).mockImplementationOnce(async(_,r)=>({
    ...reply(r),rows:reply(r).rows.slice(1),skipped:[{...r.rows[0],reason:'Version conflict'}],
  }));
  await edits.batch('confirm',[suggestion(1),suggestion(2)],'Engineer');
  expect(edits.batchSkipped).toMatchObject([{step_token:'1(b)',reason:'Version conflict'}]);
  expect(edits.snapshot.get(rowKey(row(1)))!.saved).toEqual(manual);
  expect(edits.snapshot.get(rowKey(row(2)))!.saved?.decision?.outcome).toBe('pass');
  expect(edits.batchIssue).toMatch(/Version conflict/);
});

it('never clears a newer mounted session’s unsent input when a late save finishes',async()=>{
  let release!:()=>void;
  vi.mocked(submitWorksheetBatch).mockImplementationOnce((_,r)=>new Promise(resolve=>{release=()=>resolve(reply(r));}));
  const previous=store();
  previous.change(row(1));previous.change(row(2));await next();
  previous.stop();
  const current=store();
  expect(current.snapshot.get(rowKey(row(1)))!.status).toBe('failed');
  current.change({...row(1),result:'Retain on reopen'});
  current.stop();
  release();await next();
  expect(store().snapshot.get(rowKey(row(1)))!.value.result).toBe('Retain on reopen');
  expect(submitWorksheetBatch).toHaveBeenCalledOnce();
});

it('retains a newly typed observation if the setting changes just before confirmation and requires explicit review',async()=>{
  const edits=store();
  const value=suggestion(1);
  vi.mocked(confirmWorksheetResult)
    .mockRejectedValueOnce(new ApiRequestError('Project Leader changed. Review the current name before confirming.',409,null))
    .mockImplementationOnce(async(_,r)=>({...respond(r),decision:{
      outcome:r.outcome,confirmed_by:r.confirmed_by,confirmed_at:'2026-12-16',
    }}));
  edits.change(value);
  edits.confirm(value,'pass','Previous');
  expect(confirmWorksheetResult).toHaveBeenCalledWith('A',expect.objectContaining({review_token:empty.review_token}));
  await next();
  expect(edits.snapshot.get(rowKey(value))).toMatchObject({status:'rejected',value});
  expect(confirmWorksheetResult).toHaveBeenCalledOnce();
  expect(getWorksheetDrafts).not.toHaveBeenCalled();
  edits.confirm(value,'pass','Current');
  await next();
  expect(edits.snapshot.get(rowKey(value))!.saved?.decision?.confirmed_by).toBe('Current');
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});


it('lets the engineer recheck a renamed project without discarding a combined manual save',async()=>{
  const edits=store();
  const updated={...empty,review_token:'updated'};
  vi.mocked(getWorksheetDrafts).mockResolvedValue(updated);
  vi.mocked(submitWorksheetBatch).mockRejectedValueOnce(new ApiRequestError('Project or Matrix changed.',409,null));
  edits.change(row(1));
  edits.change(row(2));
  await next();
  expect(edits.canRecheckInput).toBe(true);
  edits.stop();
  const reopened=new WorksheetEdits(updated);
  reopened.subscribe(()=>{});
  for (const i of [1,2]) expect(reopened.snapshot.get(rowKey(row(i)))).toMatchObject({
    status:'failed',value:{result:'Test '+i},
  });
  await next();
  expect(submitWorksheetBatch).toHaveBeenCalledOnce();
  expect(confirmWorksheetResult).not.toHaveBeenCalled();
  reopened.retry(rowKey(row(1)));
  await next();
  expect(reopened.snapshot.get(rowKey(row(1)))?.saved?.result).toBe('Test 1');
  expect(reopened.snapshot.get(rowKey(row(2)))?.value.result).toBe('Test 2');
  expect(reopened.canRecheckInput).toBe(false);
});
