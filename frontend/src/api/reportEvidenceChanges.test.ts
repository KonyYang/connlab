import {expect,it,vi} from 'vitest';
import {beginProgressChange,resultChanged,shareCoverage,watchResultChanges} from './reportEvidenceChanges';
import type {ReportCoverage} from './reportAuthoringBatch';
import './runtime.testHelpers';

it('does not share a stale coverage read after signing when the Word revision stays unchanged',async()=>{
  const read=vi.fn(async()=>({} as ReportCoverage));
  const first=shareCoverage('project',1,read);
  expect(shareCoverage('project',1,read)).toBe(first);
  resultChanged('project');
  const fresh=shareCoverage('project',1,read);
  expect(fresh).not.toBe(first);
  await Promise.all([first,fresh]);
  expect(read).toHaveBeenCalledTimes(2);
});

it('only invalidates other windows on the same project and releases its channel',()=>{
  const open=new Set<Channel>();
  class Channel {
    constructor(public name:string){open.add(this);}
    onmessage?:(event:{data:unknown})=>void;
    postMessage(data:unknown){for (const c of open) if (c!==this && c.name===this.name) c.onmessage?.({data});}
    close(){open.delete(this);}
  }
  vi.stubGlobal('BroadcastChannel',Channel);
  try {
    const refresh=vi.fn();
    const close=watchResultChanges('p',refresh);
    resultChanged('p');
    expect(refresh).not.toHaveBeenCalled();
    const other=new Channel([...open][0].name);
    other.postMessage({tab:'another window'});
    expect(refresh).toHaveBeenCalledOnce();
    other.postMessage({tab:'another window',project:'different'});
    other.postMessage({tab:'another window',project:'p',note:true});
    expect(refresh).toHaveBeenCalledOnce();
    const registry=vi.fn();
    const stop=watchResultChanges(null,registry);
    const progress=vi.fn();
    const closeProgress=watchResultChanges('p',progress,'progress');
    other.postMessage({tab:'another window',project:'p',management:true});
    expect(progress).toHaveBeenCalledOnce();
    expect(registry).toHaveBeenCalledOnce();
    expect(refresh).toHaveBeenCalledOnce();
    const writing=vi.fn(), check=vi.fn();
    const stopWriting=watchResultChanges('p',check,'progress',writing);
    const local=beginProgressChange('p','local');
    local();
    const hint=(request:string,active:boolean,project='p')=>other.postMessage({
      tab:'another window',project,progress:{request,writing:active},
    });
    hint('not our project',true,'other');
    expect(writing).not.toHaveBeenCalled();
    hint('first',true);
    hint('second',true);
    hint('first',false);
    expect(writing).toHaveBeenLastCalledWith(true);
    expect(check).not.toHaveBeenCalled();
    hint('second',false);
    expect(writing).toHaveBeenLastCalledWith(false);
    expect(check).toHaveBeenCalledOnce();
    expect(progress).toHaveBeenCalledOnce();
    expect(refresh).toHaveBeenCalledOnce();
    vi.useFakeTimers();
    try {
      hint('closed',true);
      vi.advanceTimersByTime(30000);
      expect(check).toHaveBeenCalledTimes(2);
      expect(writing).toHaveBeenLastCalledWith(false);
      hint('closing',true);
      stopWriting?.();
      vi.runAllTimers();
      expect(check).toHaveBeenCalledTimes(2);
    } finally { vi.useRealTimers(); }
    closeProgress?.();
    other.postMessage({tab:'another window',project:'different'});
    expect(registry).toHaveBeenCalledTimes(2);
    expect(refresh).toHaveBeenCalledOnce();
    stop?.();
    close?.();
    other.close();
    expect(open.size).toBe(0);
  } finally {vi.unstubAllGlobals();}
});
