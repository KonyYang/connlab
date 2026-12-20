import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import '../../api/runtime.testHelpers';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import {saveReport} from '../../api/reportSave';
import {ReportDrafts,emptyDraft} from './reportDrafts';
import {ReportContentEditor} from './ReportContentEditor';
import {PreviewContext} from './previewInputs';

vi.mock('../../api/reportSave',()=>({saveReport:vi.fn()}));

function version(revision:number): ReportAuthoringState {
  return {
    project_id:'P',revision,sources:[],mappings:[],base_source_id:'base',
    live:{status:'current',message:'',file_name:'Report.docx',protected:false,versions:[],legacy_purpose:''},
    context:{dl_number:'Fixture',matrix_id:'M',steps:[]},
    outputs:[{output_id:'W'+revision,file_name:'Report.docx',operation:'select_base',status:'needs_review',
      issues:[],base_source_id:'base',download_url:'/working',artifact:{sha256:String(revision).repeat(64)}}],
  };
}
const samples={id:'samples',number:3,title:'3. Sample description',blocks:[]};
const edit=(revision:number,text:string)=>({...emptyDraft(version(revision),samples),edits:{p:{id:'p',text}}});
const open=(revision:number)=>new ReportDrafts(version(revision),vi.fn());

beforeEach(()=>{localStorage.clear();sessionStorage.clear();});
afterEach(cleanup);

it('preserves both a quarantined version and rejected edits through a partial save and a restart',()=>{
  open(1).update(edit(1,'Manual text on old Word'));
  const current=open(2);
  expect(current.dirty).toBe(false);
  expect(current.stale).toContain('Manual text on old Word');
  current.update(edit(2,'Retry after review'));
  expect(current.advance(version(3),{'chapter:samples':edit(3,'Retry after review')})).toBe(true);
  sessionStorage.clear();
  const reopened=open(3);
  expect(reopened.stale).toContain('Manual text on old Word');
  expect(reopened.stale).not.toContain('Retry after review');
  expect(reopened.chapter('samples')).toEqual(edit(3,'Retry after review'));
  reopened.discardEarlier();
  expect(open(3).stale).toBeFalsy();
  expect(open(3).chapter('samples')).toEqual(edit(3,'Retry after review'));
});

it('keeps earlier versions apart from current input, including after a full save or a stale-window discard',()=>{
  open(1).update(edit(1,'Earlier one'));
  const second=open(2);
  second.update(edit(2,'Earlier two'));
  expect(second.problem).toBe('');
  sessionStorage.clear();
  const third=open(3);
  const outdated=open(3);
  third.update(edit(3,'Active edit'));
  outdated.discardEarlier();
  expect(outdated.problem).toMatch(/another window/i);
  expect(third.advance(version(4),{})).toBe(true);
  sessionStorage.clear();
  const latest=open(4);
  expect(latest.dirty).toBe(false);
  expect(latest.stale).toContain('Earlier one');
  expect(latest.stale).toContain('Earlier two');
  expect(latest.stale).not.toContain('Active edit');
  latest.update(edit(4,'Current'));
  latest.discard();
  expect(open(4).dirty).toBe(false);
  expect(open(4).stale).toContain('Earlier one');
});

it('uses the dedicated creation and original preview for a selected same-project legacy Word file',async()=>{
  const state=version(1);
  state.live={...state.live!,status:'preparing',selected_legacy:true,can_create:true};
  const create=vi.fn();
  const original=vi.fn();
  const readOutline=vi.fn().mockResolvedValue({output_id:'W1',revision:1,chapters:[samples]});
  render(<PreviewContext.Provider value={{onActiveChange:vi.fn()}}>
    <ReportContentEditor projectId="P" state={state} disabled={false} llcr={null} equipment={null}
      onChanged={vi.fn()} beginOperation={()=>vi.fn()} saveRef={{current:null}} importActions={()=>null}
      onPrepareAction={create} retainedPreview={<button onClick={original}>Preview retained draft</button>}
      fileActions={null} onOpenReportInWord={vi.fn()} leaveTool={()=>true} worksheetDisabled={false}
      onWorksheetPendingChange={vi.fn()} onDirtyChange={vi.fn()} readOutline={readOutline} showHeader={false}
      onHeaderShown={vi.fn()} handledLink="" setHandledLink={vi.fn()} onCompareProject={vi.fn()}
      revisionEditing={false} onRevisionEditingChange={vi.fn()}/>
  </PreviewContext.Provider>);
  const button=await screen.findByRole('button',{name:'Create report'});
  await waitFor(()=>expect(button).toHaveProperty('disabled',false));
  expect(screen.queryByRole('button',{name:'Preview report'})).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Preview retained draft'}));
  expect(original).toHaveBeenCalledOnce();
  fireEvent.click(button);
  await waitFor(()=>expect(create).toHaveBeenCalledWith(state,button));
  expect(saveReport).not.toHaveBeenCalled();
});
