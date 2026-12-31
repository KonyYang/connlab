import '../../api/runtime.testHelpers';
import {beforeEach, describe, expect, it, vi} from 'vitest';
import {act, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {ReportWorkspace} from './ReportWorkspace';
import {savedReport} from './reportSave.testHelpers';
import type {ReportChapter} from '../../api/reportChapters';
import {ApiRequestError, requestBlobResponse, requestJson} from '../../api/client';
import {runtimeSessionStorage} from '../../runtimeEnvironment';
import {downloadBlob} from './downloadBlob';
import type {ReportAuthoringState} from '../../api/reportAuthoring';

vi.mock('../../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../../api/client')>(),
  requestJson:vi.fn(),
  requestBlobResponse:vi.fn(),
  fetchReportWorkspace:async()=>({datasets:[],report_revisions:[]}),
}));
vi.mock('./downloadBlob',()=>({downloadBlob:vi.fn()}));

const name='DL-005 Rev_A.docx';
const report:ReportAuthoringState={
  project_id:'demo',revision:3,sources:[],mappings:[],base_source_id:'approved',
  context:{dl_number:'DL-005',matrix_id:'',steps:[]},
  live:{status:'current',internal:true,message:'',file_name:name,protected:false,versions:[],legacy_purpose:''},
  outputs:[{output_id:'saved',file_name:name,operation:'prepare_base',status:'needs_review',
    issues:[],base_source_id:'approved',download_url:'/saved',artifact:{sha256:'internal'}}],
};
const root='/api/projects/demo/report-workspace/authoring';
const calls=vi.mocked(requestJson);
const commands=(action:string)=>calls.mock.calls.filter(([path])=>
  path===root+'/live/'+action || path.startsWith(root+'/live/'+action+'?'));
const click=(name:string)=>fireEvent.click(screen.getByRole('button',{name}));
async function openTools() {
  const trigger=await screen.findByRole('button',{name:'More tools'});
  if (trigger.getAttribute('aria-expanded')!=='true') fireEvent.click(trigger);
}
async function activate(name:string) {
  const button=await screen.findByRole('button',{name});
  await waitFor(()=>expect(button.hasAttribute('disabled')).toBe(false),{timeout:3500});
  await act(async()=>{fireEvent.click(button);});
}
async function recover(name:string) {
  await activate('Recover or import…');
  await activate(name);
}
const unavailableEditorVersion = 'The saved editor version could not be opened.';
function failToResume():never {
  throw new ApiRequestError(unavailableEditorVersion,409,{code:'saved_draft_unavailable',message:unavailableEditorVersion});
}
const response={review:'verified',details:['All chapters and appendices'],warnings:['One protected drawing']};

function setup(state:ReportAuthoringState,run:(route:string,body:any)=>unknown=()=>({}),chapters:ReportChapter[]=[]) {
  calls.mockImplementation(async(path,options)=>{
    if(path===root+'/live/sync?internal=true')return {...state};
    if(path.includes('/chapters'))return {revision:state.revision,output_id:'saved',chapters};
    if(path.includes('/project-information'))return {fields:[],warnings:[]};
    const body=options?.body;
    return run(path.replace(root+'/live/','').split('?')[0],typeof body==='string'?JSON.parse(body):body);
  });
  render(<ReportWorkspace projectId="demo" onBack={()=>{}}/>);
}

describe('Internal report · one-way output',()=>{
  beforeEach(()=>{vi.clearAllMocks();sessionStorage.clear();localStorage.clear();runtimeSessionStorage.removeItem('report-generation:demo');});

  it('commits the focused appendix before inspecting and generating once without a modal',async()=>{
    const chapters:ReportChapter[]=[{id:'A',number:null,title:'Appendix A',
      blocks:[{id:'p',kind:'paragraph',editable:true,text:'Earlier'}]}];
    const state={...report};
    const actions:string[]=[];
    setup(state,(route,body)=>{
      if(route===root+'/save') {
        actions.push('save '+body.chapters[0].request.edits[0].text);
        state.revision++;
        chapters[0].blocks[0]={...chapters[0].blocks[0],text:'Last key.'};
        return savedReport({...state})('demo',body);
      }
      if(route==='inspect-output') {
        actions.push('inspect '+body.expected_revision+' '+body.current_content);
        return {file_name:name,target_review:'empty-target',exists:false,working_copy:true,sha256:'',candidates:[]};
      }
      if(route==='generate') {
        actions.push('write '+body.expected_revision+' '+body.target_review+' '+body.current_content);
        return {...state,live:{...state.live,generated_current:true,generated_working_copy:true,generated_name:name,generation_id:body.request_id}};
      }
      return [];
    },chapters);
    fireEvent.click(await screen.findByRole('button',{name:'Appendix A'}));
    const field=await screen.findByDisplayValue('Earlier');
    field.focus();
    fireEvent.change(field,{target:{value:'Last key.'}});
    const generate=screen.getByRole('button',{name:'Generate Report'});
    fireEvent.click(generate); fireEvent.click(generate);
    await waitFor(()=>expect(actions).toEqual(['save Last key.','inspect 4 true','write 4 empty-target true']));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.queryByText('Report saved.')).toBeNull();
    const output=await screen.findByRole('button',{name:'Open Word output'});
    expect(output.textContent).toContain('Draft');
    expect(output.getAttribute('aria-description')).toContain('Not for release');
  });

  it('autosaves a chapter without generating or showing a success receipt',async()=>{
    const chapters:ReportChapter[]=[{id:'A',number:null,title:'Appendix A',
      blocks:[{id:'p',kind:'paragraph',editable:true,text:'First'}]}];
    const state={...report};
    setup(state,(route,body)=>{
      if(route!==root+'/save') return [];
      state.revision++;
      chapters[0].blocks[0]={...chapters[0].blocks[0],text:body.chapters[0].request.edits[0].text};
      return savedReport({...state})('demo',body);
    },chapters);
    fireEvent.click(await screen.findByRole('button',{name:'Appendix A'}));
    const field=await screen.findByDisplayValue('First');
    fireEvent.change(field,{target:{value:'Second'}});
    fireEvent.change(field,{target:{value:'Final'}});
    await waitFor(()=>expect(state.revision).toBe(4),{timeout:3500});
    expect(await screen.findByDisplayValue('Final')).toBeTruthy();
    expect(commands('generate')).toHaveLength(0);
    expect(commands('inspect-output')).toHaveLength(0);
    expect(screen.queryByText('Report saved.')).toBeNull();
  });

  it('keeps typing through a chapter autosave and sends only the new text on the next save',async()=>{
    const chapters:ReportChapter[]=[{id:'A',number:null,title:'Appendix A',
      blocks:[{id:'p',kind:'paragraph',editable:true,text:'First'}]}];
    const state={...report};
    let finish!:()=>void;
    const gate=new Promise<void>(resolve=>{finish=resolve;});
    const sent:string[]=[];
    setup(state,async(route,body)=>{
      if(route!==root+'/save') return [];
      sent.push(body.chapters[0].request.edits[0].text);
      if(sent.length===1) await gate;
      state.revision++;
      chapters[0]={...chapters[0],blocks:[{...chapters[0].blocks[0],text:sent.at(-1)!}]};
      return savedReport({...state})('demo',body);
    },chapters);
    fireEvent.click(await screen.findByRole('button',{name:'Appendix A'}));
    const field=await screen.findByDisplayValue('First') as HTMLTextAreaElement;
    field.focus();
    fireEvent.change(field,{target:{value:'Second'}});
    await waitFor(()=>expect(sent).toEqual(['Second']),{timeout:3500});
    expect(field.matches(':disabled')).toBe(false);
    fireEvent.change(field,{target:{value:'Second 123456'}});
    field.setSelectionRange(7,11,'backward');
    await act(async()=>{finish();});
    await waitFor(()=>expect(state.revision).toBe(4));
    const next=await screen.findByDisplayValue('Second 123456') as HTMLTextAreaElement;
    expect(document.activeElement).toBe(next);
    expect([next.selectionStart,next.selectionEnd,next.selectionDirection]).toEqual([7,11,'backward']);
    await waitFor(()=>expect(sent).toEqual(['Second','Second 123456']),{timeout:3500});
    expect(screen.queryByRole('alert')).toBeNull();
    expect(commands('generate')).toHaveLength(0);
  },9000);
  it.each([true,false])('persists earlier sections while the paragraph stays focused (already edited: %s)',async(edited)=>{
    const chapters:ReportChapter[]=['A','B'].map(id=>({id,number:null,title:'Appendix '+id,
      blocks:[{id:'text-'+id,kind:'paragraph',editable:true,text:'Initial '+id}]}));
    const state={...report};
    let finish!:()=>void;
    const gate=new Promise<void>(resolve=>{finish=resolve;});
    const sent:Record<string,string>[]=[];
    setup(state,async(route,body)=>{
      if(route!==root+'/save') return [];
      const edits:Record<string,string>={};
      for (const part of body.chapters) edits[part.request.chapter_id]=part.request.edits[0].text;
      sent.push(edits);
      if (sent.length===1) await gate;
      state.revision++;
      for (const [i,item] of chapters.entries()) {
        if (edits[item.id]) chapters[i]={...item,blocks:[{...item.blocks[0],text:edits[item.id]}]};
      }
      return savedReport({...state})('demo',body);
    },chapters);
    for (const id of ['A','B']) {
      fireEvent.click(await screen.findByRole('button',{name:'Appendix '+id}));
      const field=await screen.findByDisplayValue('Initial '+id);
      field.focus();
      if (id==='A' || edited) fireEvent.change(field,{target:{value:'Updated '+id}});
    }
    const input=screen.getByDisplayValue(edited?'Updated B':'Initial B') as HTMLTextAreaElement;
    expect(document.activeElement).toBe(input);
    const first=edited ? {A:'Updated A',B:'Updated B'} : {A:'Updated A'};
    await waitFor(()=>expect(sent).toEqual([first]),{timeout:3500});
    expect(input.disabled).toBe(false);
    fireEvent.change(input,{target:{value:'Updated B again'}});
    input.setSelectionRange(2,6,'backward');
    await act(async()=>{finish();});
    await waitFor(()=>expect(state.revision).toBe(4));
    const tail=await screen.findByDisplayValue('Updated B again') as HTMLTextAreaElement;
    expect(document.activeElement).toBe(tail);
    expect([tail.selectionStart,tail.selectionEnd,tail.selectionDirection]).toEqual([2,6,'backward']);
    await waitFor(()=>expect(sent).toEqual([first,{B:'Updated B again'}]),{timeout:3500});
    await waitFor(()=>expect(state.revision).toBe(5));
    expect(screen.queryByRole('alert')).toBeNull();
    expect(commands('generate')).toHaveLength(0);
    fireEvent.click(await screen.findByRole('button',{name:'Appendix A'}));
    expect(await screen.findByDisplayValue('Updated A')).toBeTruthy();
  },10500);

  it('keeps a new paragraph typed while an earlier section is being saved',async()=>{
    const state={...report};
    const chapters:ReportChapter[]=[
      {id:'a',number:null,title:'Appendix A',blocks:[{id:'aa',kind:'paragraph',editable:true,text:'Earlier section'}]},
      {id:'goal',number:1,title:'1. Purpose',blocks:[{id:'p',kind:'paragraph',editable:true,text:'Observation'}]},
    ];
    let finish!:()=>void;
    const gate=new Promise<void>(resolve=>{finish=resolve;});
    const submitted:unknown[]=[];
    setup(state,async(route,body)=>{
      if(route==='/api/report-templates/purpose') return {templates:[]};
      if(route!==root+'/save') return [];
      submitted.push(body.chapters.map((part:{request:unknown})=>part.request));
      if (submitted.length===1) {
        await gate;
        chapters[0].blocks=[{id:'aa',kind:'paragraph',editable:true,text:'Revised section'}];
      } else {
        chapters[1].blocks=['Observation 1','Observation 2'].map((text,id)=>({
          id:'p'+id,kind:'paragraph',editable:true,text,
        }));
      }
      state.revision++;
      return savedReport({...state})('demo',body);
    },chapters);
    fireEvent.click(await screen.findByRole('button',{name:'Appendix A'}));
    fireEvent.change(await screen.findByDisplayValue('Earlier section'),{target:{value:'Revised section'}});
    fireEvent.click(await screen.findByRole('button',{name:'1. Purpose'}));
    const field=await screen.findByDisplayValue('Observation');
    act(()=>field.focus());
    await waitFor(()=>expect(submitted).toHaveLength(1),{timeout:3500});
    fireEvent.change(field,{target:{value:'Observation 1\nOb'}});
    await act(async()=>{finish();});
    await waitFor(()=>expect(state.revision).toBe(4));
    const current=screen.getByDisplayValue(/Observation 1\s+Ob/) as HTMLTextAreaElement;
    expect(document.activeElement).toBe(current);
    expect(current.disabled).toBe(false);
    fireEvent.change(current,{target:{value:'Observation 1\nObservation 2'}});
    act(()=>current.blur());
    await waitFor(()=>expect(submitted).toHaveLength(2),{timeout:3500});
    expect(submitted).toMatchObject([[{chapter_id:'a'}],[{chapter_id:'goal',edits:[
      {id:'p',paragraphs:['Observation 1','Observation 2']},
    ]}]]);
    expect(screen.queryByRole('alert')).toBeNull();
  },10500);

  it('waits through a short project lock on entry without retrying any save or conversion',async()=>{
    const busy='Project folder generation is already running.';
    calls.mockImplementationOnce(async()=>{throw new ApiRequestError(busy,409,busy);});
    setup(report);
    await screen.findByText(name);
    expect(commands('sync?internal=true')).toHaveLength(2);
    expect(commands('status')).toHaveLength(0);
    expect(commands('inspect-output')).toHaveLength(0);
    expect(screen.queryByText(busy)).toBeNull();
  });
  it('enters without an output and never checks a project file on focus',async()=>{
    setup(report);
    await screen.findByText(name);
    fireEvent.focus(window);
    fireEvent(document,new Event('visibilitychange'));
    expect(commands('sync?internal=true')).toHaveLength(1);
    expect(commands('status')).toHaveLength(0);
    expect(commands('inspect-output')).toHaveLength(0);
    expect(screen.queryByRole('button',{name:'Open Word output'})).toBeNull();
    expect(screen.queryByRole('button',{name:'Save report'})).toBeNull();
    expect(screen.queryByRole('button',{name:'Editor versions'})).toBeNull();
    await openTools();
    expect(screen.getByRole('button',{name:'Save report'})).toBeTruthy();
    expect(screen.queryByText('Open report in Word')).toBeNull();
  });

  it('allows internal editing while a long filename needs review and generates only after explicit naming',async()=>{
    const proto=HTMLDialogElement.prototype;
    const original={showModal:proto.showModal,close:proto.close};
    Object.assign(proto,{showModal(this:HTMLDialogElement){this.open=true;},close(this:HTMLDialogElement){this.open=false;}});
    try {
      const title='Mechanical test '.repeat(21).trim();
      const proposed='DL-005 '+title+' Report_Rev_A.docx';
      const corrected='DL-005 Mechanical test Report_Rev_A.docx';
      const live={...report.live!,file_name:proposed,filename_review:true,message:'Edit the filename before generating Word.'};
      const output={...report.outputs[0],file_name:'DL-005 Report_Rev_A.docx'};
      setup({...report,outputs:[output],live},route=>route==='draft-name'?
        {...report,revision:4,live:{...report.live!,file_name:corrected},outputs:[{...output,file_name:corrected}]}:{});
      await screen.findByText(live.message);
      await openTools();
      await waitFor(()=>expect(screen.getByRole('button',{name:'Save report'}).hasAttribute('disabled')).toBe(false));
      expect(screen.getByRole('button',{name:'Generate Report'}).hasAttribute('disabled')).toBe(true);
      await activate('Edit draft filename');
      const field=screen.getByLabelText('Product and test wording');
      expect(field).toHaveProperty('value',title);
      fireEvent.change(field,{target:{value:'Mechanical test'}});
      fireEvent.keyDown(field,{ctrlKey:true,key:'s'});
      expect(calls.mock.calls.filter(([path])=>path===root+'/save')).toHaveLength(0);
      expect(commands('draft-name')).toHaveLength(0);
      await activate('Set filename');
      await screen.findByText(corrected);
      expect(JSON.parse(String(commands('draft-name')[0][1]?.body))).toEqual({expected_revision:3,output_id:'saved',title:'Mechanical test'});
      expect(screen.queryByRole('button',{name:'Edit draft filename'})).toBeNull();
      await waitFor(()=>expect(screen.getByRole('button',{name:'Generate Report'}).hasAttribute('disabled')).toBe(false));
      expect(commands('generate')).toHaveLength(0);
    } finally {Object.assign(proto,original);}
  });

  it('saves an appendix using Ctrl+S without inspecting or generating Word, and identifies it in the receipt',async()=>{
    const chapters:ReportChapter[]=['A','B'].map(id=>({id,number:null,title:'Appendix '+id,
      blocks:[{id:'p'+id,editable:true,kind:'paragraph',text:'Initial '+id}]}));
    const state={...report};
    setup(state,(route,body)=>{
      if(route!==root+'/save')return [];
      state.revision=4;
      chapters[1].blocks=[{id:'pB',kind:'paragraph',text:body.chapters[0].request.edits[0].text,editable:true}];
      return savedReport({...state})('demo',body);
    },chapters);
    fireEvent.click(await screen.findByRole('button',{name:'Appendix B'}));
    const field=await screen.findByDisplayValue('Initial B');
    fireEvent.change(field,{target:{value:'Edited B'}});
    expect(screen.getByRole('button',{name:'Generate Report'}).hasAttribute('disabled')).toBe(false);
    fireEvent.keyDown(field,{ctrlKey:true,key:'s',isComposing:true});
    expect(calls.mock.calls.filter(([path])=>path===root+'/save')).toHaveLength(0);
    fireEvent.keyDown(field,{ctrlKey:true,key:'s'});
    await openTools();
    await screen.findByRole('button',{name:'View receipt'});
    expect(screen.queryByText('Report saved.')).toBeNull();
    expect(calls.mock.calls.filter(([path])=>path===root+'/save')).toHaveLength(1);
    expect(commands('inspect-output')).toHaveLength(0);
    expect(commands('generate')).toHaveLength(0);
    click('View receipt');
    const receipt=within(screen.getByRole('dialog',{name:'Save receipt'}));
    expect(receipt.getByText('Appendix B')).toBeTruthy();
    expect(receipt.queryByText('Appendix A')).toBeNull();
  });

  it.each(['M1','another'])('offers a direct step link only for the active Matrix on a rejected output (%s)',async matrix=>{
    const reason='Group 1 · Step 2 · Test condition · Report 450A · Matrix 500 A. Check this step.';
    setup({...report,context:{...report.context,matrix_id:'M1'}},route=>{
      if(route==='inspect-output') throw new ApiRequestError(reason,409,{code:'report_step_review',message:reason,
        project_id:'demo',matrix_id:matrix,group_id:'group1',row_id:'heat',step_token:'2'});
      return [];
    },[{id:'purpose',number:1,title:'Purpose',blocks:[]},{id:'results-id',number:6,title:'Test results',blocks:[]}]);
    await activate('Generate Report');
    const panel=within(await screen.findByRole('dialog',{name:'Generate Report'}));
    expect(await panel.findByText(reason)).toBeTruthy();
    expect(!!panel.queryByRole('button',{name:'Review step'})).toBe(matrix==='M1');
    await activate('Back to editor');
    expect(commands('generate')).toHaveLength(0);
  });

  it('returns to current inputs on a rejected inspection without asking to recheck the folder',async()=>{
    const reason='Group 1 · Step 2 · Test condition · Report 450A · Matrix 500 A. Check this step.';
    setup(report,route=>{
      if(route==='inspect-output')throw new ApiRequestError(reason,409,reason);
      return [];
    });
    await activate('Generate Report');
    await screen.findByText(reason);
    expect(screen.queryByRole('button',{name:'Check output location'})).toBeNull();
    expect(commands('generate')).toHaveLength(0);
    expect(runtimeSessionStorage.getItem('report-generation:demo')).toBeNull();
    await activate('Back to editor');
    await waitFor(()=>expect(screen.queryByRole('dialog')).toBeNull());
    expect(commands('inspect-output')).toHaveLength(1);
  });

  it('blocks output when a target cannot be safely identified',async()=>{
    setup(report,route=>route==='inspect-output'?
      {exists:true,replace_allowed:false,reason:'Keep this file.',sha256:'protected',file_name:name,candidates:[]}:{});
    await activate('Generate Report');
    await screen.findByText('Keep this file.');
    click('Overwrite');
    click('Move existing file to History and generate');
    expect(commands('generate')).toHaveLength(0);
  });

  it('keeps an imported report editable but requires a revision for generation',async()=>{
    setup({...report,live:{...report.live!,imported_revision:true}});
    await openTools();
    await screen.findByRole('button',{name:'Recover or import…'});
    expect(screen.getByRole('button',{name:'Generate Report'}).hasAttribute('disabled')).toBe(true);
    await waitFor(()=>expect(screen.getByRole('button',{name:'Save report'}).hasAttribute('disabled')).toBe(false));
    expect(commands('generate')).toHaveLength(0);
  });

  it('checks a lost internal save and a lost output once in the background without a second write',async()=>{
    const chapters:ReportChapter[]=[{id:'A',number:null,title:'Appendix A',
      blocks:[{id:'p',kind:'paragraph',editable:true,text:'Initial'}]}];
    const state={...report};
    const requests:any[]=[];
    setup(state,async(route,body)=>{
      if(route===root+'/save') {
        requests.push(body);
        if (!body.receipt_only) {
          state.revision++;
          chapters[0].blocks[0]={...chapters[0].blocks[0],text:'Updated'};
          throw new TypeError('Failed to fetch');
        }
        return {...await savedReport({...state})('demo',body),replayed:true};
      }
      if(route==='inspect-output')return {exists:false,target_review:'clear',file_name:name,working_copy:true};
      if(route==='generate') {
        requests.push(body);
        if (!body.receipt_only) throw new SyntaxError('Truncated reply');
        return {...state,live:{...state.live,generated_name:name,generated_current:true,generation_id:body.request_id}};
      }
      return [];
    },chapters);
    fireEvent.click(await screen.findByRole('button',{name:'Appendix A'}));
    fireEvent.change(await screen.findByDisplayValue('Initial'),{target:{value:'Updated'}});
    await activate('Generate Report');
    await screen.findByRole('button',{name:'Open Word output'});
    expect(requests).toHaveLength(4);
    for(const i of [0,2]){
      expect(requests[i].receipt_only).toBeUndefined();
      expect(requests[i+1]).toEqual({...requests[i],receipt_only:true});
    }
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('requires reviewed replacement, then checks only the original request after a dropped reply',async()=>{
    const requests:any[]=[];
    setup(report,(route,body)=>{
      if(route==='inspect-output')return {exists:true,replace_allowed:true,target_review:'inspected-location',sha256:'observed',file_name:name,candidates:[]};
      if(route!=='generate')return {};
      requests.push(body);
      if(!body.receipt_only)throw new Error('Offline');
      return {...report,live:{...report.live,generated_name:name,generated_current:true,generation_id:body.request_id}};
    });
    await activate('Generate Report');
    const replace=await screen.findByRole('button',{name:'Move existing file to History and generate'});
    expect(screen.getByText(/from the current entries/)).toBeTruthy();
    expect(screen.getByRole('button',{name:'Cancel'})).toBeTruthy();
    expect(screen.getByRole('button',{name:'Overwrite'})).toBeTruthy();
    expect(requests).toHaveLength(0);
    fireEvent.click(replace);
    fireEvent.click(await screen.findByRole('button',{name:'Check receipt'}));
    await waitFor(()=>expect(screen.getByRole('button',{name:'Open Word output'}).hasAttribute('disabled')).toBe(false));
    expect(requests).toEqual([{current_content:true,expected_revision:3,request_id:expect.any(String),target_review:'inspected-location',replace_sha256:'observed',existing_file_action:'archive'},
      {...requests[0],receipt_only:true}]);
  });

  it.each(['report_generation_review','report_generation_missing'])(
    'returns from a %s receipt to the editor before refreshing the content and target',async code=>{
      const key='report-generation:demo';
      const request={expected_revision:2,request_id:'interrupted',replace_sha256:'old'};
      runtimeSessionStorage.setItem(key,JSON.stringify(request));
      const actions:string[]=[];
      const chapters:ReportChapter[]=[{id:'A',number:null,title:'Appendix A',
        blocks:[{id:'p',kind:'paragraph',editable:true,text:'Initial'}]}];
      const state={...report};
      setup(state,(route,body)=>{
        if(route==='generate' && body.receipt_only)throw new ApiRequestError('No installation was recorded.',409,{code});
        if(route===root+'/save'){
          const text=body.chapters[0].request.edits[0].text;
          actions.push('save '+text);
          state.revision++;
          chapters[0].blocks[0]={...chapters[0].blocks[0],text};
          return savedReport({...state})('demo',body);
        }
        if(route==='inspect-output') {
          actions.push('inspect '+body.expected_revision+' '+body.current_content);
          return {exists:false,target_review:'clear',file_name:name,working_copy:true};
        }
        if(route==='generate') {
          actions.push('write '+body.expected_revision+' '+body.current_content);
          return {...state,live:{...state.live,generation_id:body.request_id}};
        }
        return [];
      },chapters);
      await activate('Appendix A');
      fireEvent.change(await screen.findByDisplayValue('Initial'),{target:{value:'Newest'}});
      await activate('Generate Report');
      await activate('Check receipt');
      await screen.findByText(/No installation was recorded/);
      expect(screen.queryByRole('button',{name:'Check receipt'})).toBeNull();
      expect(runtimeSessionStorage.getItem(key)).toBeNull();
      expect(actions).toEqual([]);
      expect(screen.queryByRole('button',{name:'Check output location'})).toBeNull();
      expect(screen.queryByRole('button',{name:'Generate Word copy'})).toBeNull();
      expect(commands('generate').map(([,opts])=>JSON.parse(String(opts?.body)))).toEqual([{...request,receipt_only:true}]);
      await activate('Back to editor');
      expect(screen.getByDisplayValue('Newest')).toBeTruthy();
      await activate('Generate Report');
      await waitFor(()=>expect(actions).toEqual(['save Newest','inspect 4 true','write 4 true']));
    });

  it('reports an older generation receipt without marking the current draft as generated',async()=>{
    const key='report-generation:demo';
    runtimeSessionStorage.setItem(key,JSON.stringify({expected_revision:2,request_id:'old',replace_sha256:''}));
    setup(report,()=>({...report,live:{...report.live!,checked_generation_id:'old',generation_id:'new',generated_current:false}}));
    await activate('Generate Report');
    await activate('Check receipt');
    await screen.findByText(/The original report was generated/);
    expect(screen.queryByRole('button',{name:'Open Word output'})).toBeNull();
    expect(commands('generate')).toHaveLength(1);
    expect(runtimeSessionStorage.getItem(key)).toBeNull();
  });

  it('previews a full published report, defaults to a new draft and binds review to the selected file',async()=>{
    setup(report,(route)=>route==='import-preview'?response:{...report,revision:4});
    await openTools();
    await recover('Import published report…');
    const file=new File(['example'],'issued.docx');
    const picker=screen.getByLabelText('Published report (.docx)');
    expect(picker.hasAttribute('hidden')).toBe(true);
    const browse=screen.getByRole('button',{name:'Choose file'});
    const cancel=within(screen.getByRole('dialog')).getByRole('button',{name:'Cancel'});
    cancel.focus();
    fireEvent.keyDown(cancel,{key:'Tab'});
    expect(document.activeElement).toBe(browse);
    fireEvent.keyDown(browse,{key:'Tab',shiftKey:true});
    expect(document.activeElement).toBe(cancel);
    const opened=vi.fn();
    picker.addEventListener('click',opened);
    await activate('Choose file');
    expect(opened).toHaveBeenCalledTimes(1);
    expect(screen.getByText('No file selected')).toBeTruthy();
    fireEvent.change(picker,{target:{files:[file]}});
    expect(screen.getByText(file.name)).toBeTruthy();
    expect(screen.queryByText('No file selected')).toBeNull();
    await activate('Review import');
    await screen.findByText('One protected drawing');
    expect(commands('import-report')).toHaveLength(0);
    fireEvent.click(screen.getByRole('radio',{name:'Replace current editor version'}));
    expect(screen.queryByText('One protected drawing')).toBeNull();
    fireEvent.click(screen.getByRole('radio',{name:'Create new editor version'}));
    await activate('Review import');
    await activate('Import report');
    await waitFor(()=>expect(commands('import-report')).toHaveLength(1));
    const data=commands('import-report')[0][1]?.body as FormData;
    expect([data.get('review'),data.get('replace'),data.get('file')]).toEqual(['verified','false',file]);
  });

  it('never adopts legacy files on entry, and binds the migration preview to its exact candidate',async()=>{
    const legacy={...report,live:{...report.live!,internal:false,status:'legacy' as const,migration_required:true,has_retained:true}};
    setup(legacy,(route)=>{
      if(route==='resume-saved-draft')return failToResume();
      if(route==='inspect-output')return {candidates:[{file_name:'old.docx',sha256:'abc'}]};
      if(route==='migration-preview')return response;
      if(route==='adopt-internal')return {...report,revision:4};
      return {};
    });
    await screen.findByRole('button',{name:'Recover or import…'});
    expect(commands('inspect-output')).toHaveLength(0);
    expect(screen.queryByText('Use previous report')).toBeNull();
    expect(screen.queryByRole('button',{name:'Import published report…'})).toBeNull();
    await recover('Review previous report…');
    expect(screen.getByRole('radio',{name:'Saved editor version'})).toBeTruthy();
    expect(screen.queryByRole('radio',{name:'Start from the approved template'})).toBeNull();
    click('Find project reports');
    fireEvent.click(await screen.findByRole('radio',{name:/old.docx/}));
    click('Preview migration');
    await screen.findByText('All chapters and appendices');
    expect(commands('adopt-internal')).toHaveLength(0);
    click('Use selected report');
    await screen.findByRole('button',{name:'Generate Report'});
    expect(JSON.parse(String(commands('adopt-internal')[0][1]?.body))).toEqual({
      choice:'project',file_name:'old.docx',sha256:'abc',expected_revision:3,review:'verified'});
  });

  it('automatically opens the saved working report without looking for an output Word file',async()=>{
    const legacy={...report,live:{...report.live!,internal:false,status:'legacy' as const,migration_required:true,has_retained:true}};
    setup(legacy,route=>route==='resume-saved-draft'?
      {...report,revision:4,live:{...report.live!,structured_content:true}}:null);
    await openTools();
    await screen.findByRole('button',{name:'Save report'});
    expect(commands('resume-saved-draft')).toHaveLength(1);
    expect(screen.queryByRole('button',{name:'Review previous report…'})).toBeNull();
    expect(JSON.parse(String(commands('resume-saved-draft')[0][1]?.body))).toEqual({expected_revision:3});
    expect(commands('inspect-output')).toHaveLength(0);
    expect(commands('generate')).toHaveLength(0);
  });

  it('opens the version saved by another window when automatic conversion loses the revision race',async()=>{
    const authoritative:ReportAuthoringState={...report,live:{...report.live!,internal:false,
      status:'legacy',migration_required:true,has_retained:true}};
    setup(authoritative,route=>{
      if (route==='resume-saved-draft'){
        authoritative.revision=4;
        authoritative.live={...report.live!,structured_content:true};
        throw new ApiRequestError('This report changed in another window.',409,null);
      }
      return {};
    });
    await openTools();
    await screen.findByRole('button',{name:'Save report'});
    expect(commands('resume-saved-draft')).toHaveLength(1);
    expect(commands('sync?internal=true')).toHaveLength(2);
    expect(screen.queryByRole('heading',{name:'Report recovery'})).toBeNull();
  });

  it('reopens the saved editor version when the Matrix changes during automatic conversion',async()=>{
    const authoritative:ReportAuthoringState={...report,live:{...report.live!,internal:false,
      status:'legacy',migration_required:true,has_retained:true}};
    setup(authoritative,route=>{
      if (route==='resume-saved-draft'){
        authoritative.revision=4;
        authoritative.context={...report.context,matrix_id:'new-matrix'};
        authoritative.live={...report.live!,structured_content:true};
        return {...authoritative};
      }
      return {};
    });
    await openTools();
    await screen.findByRole('button',{name:'Save report'});
    expect(commands('resume-saved-draft')).toHaveLength(1);
    expect(commands('sync?internal=true')).toHaveLength(2);
    expect(screen.queryByRole('heading',{name:'Report recovery'})).toBeNull();
  });

  it('keeps prior sources inside recovery when a working report cannot open',async()=>{
    const live={...report.live!,internal:false,status:'legacy' as const,migration_required:true,has_retained:true};
    setup({...report,live},route=>{
      if (route==='resume-saved-draft')return failToResume();
      return {};
    });
    await screen.findByText(unavailableEditorVersion);
    expect(screen.queryByRole('button',{name:'Review previous report…'})).toBeNull();
    expect(screen.queryByRole('button',{name:'Start from approved template…'})).toBeNull();
    await activate('Recover or import…');
    const recovery=within(screen.getByRole('dialog',{name:'Recover or import report'}));
    expect(recovery.getByRole('button',{name:'Review previous report…'})).toBeTruthy();
    expect(recovery.getByRole('button',{name:'Start from approved template…'})).toBeTruthy();
    expect(commands('inspect-output')).toHaveLength(0);
    expect(commands('adopt-internal')).toHaveLength(0);
  });

  it.each([true,false])('can review and start from the approved template with has_retained=%s',async has_retained=>{
    const live={...report.live!,internal:false,status:'legacy' as const,migration_required:true,has_retained};
    setup({...report,outputs:has_retained?report.outputs:[],live},route=>{
      if(route==='resume-saved-draft')return failToResume();
      if(route==='migration-preview')return response;
      if(route==='adopt-internal')return {...report,revision:4};
      return {};
    });
    if(has_retained) await screen.findByText(unavailableEditorVersion);
    await recover('Start from approved template…');
    await activate('Review template start');
    await screen.findByText('All chapters and appendices');
    expect(commands('adopt-internal')).toHaveLength(0);
    await activate('Start report');
    await openTools();
    await screen.findByRole('button',{name:'Save report'});
    expect(JSON.parse(String(commands('migration-preview')[0][1]?.body))).toEqual({choice:'template',expected_revision:3});
    expect(JSON.parse(String(commands('adopt-internal')[0][1]?.body))).toEqual({choice:'template',expected_revision:3,review:'verified'});
    expect(commands('inspect-output')).toHaveLength(0);
    expect(commands('generate')).toHaveLength(0);
  });

  it('keeps an issued legacy report on the formal review path',async()=>{
    const live={...report.live!,internal:false,status:'legacy' as const,migration_required:true,has_retained:true,
      issued:true,protected:true,protection_reason:'This report has been issued.'};
    setup({...report,live});
    await activate('Recover or import…');
    expect(screen.getByRole('button',{name:'Review previous report…'})).toBeTruthy();
    expect(screen.queryByRole('button',{name:'Start from approved template…'})).toBeNull();
    expect(commands('resume-saved-draft')).toHaveLength(0);
  });

  it('can continue a later saved draft without offering an unrelated standard revision',async()=>{
    const live={...report.live!,internal:false,status:'legacy' as const,migration_required:true,has_retained:true,
      legacy_template_allowed:false};
    setup({...report,live},route=>route==='resume-saved-draft'?
      {...report,revision:4,live:{...report.live!,structured_content:true}}:{});
    await openTools();
    await screen.findByRole('button',{name:'Save report'});
    expect(commands('resume-saved-draft')).toHaveLength(1);
    expect(screen.queryByRole('button',{name:'Start from approved template…'})).toBeNull();
  });

  it('can review the template again after the confirmation becomes stale',async()=>{
    const live={...report.live!,internal:false,status:'legacy' as const,migration_required:true,has_retained:true};
    let reviews=0;
    setup({...report,live},(route,body)=>{
      if(route==='resume-saved-draft')return failToResume();
      if(route==='migration-preview')return {...response,review:'template-'+(++reviews)};
      if(route==='adopt-internal'){
        if(body.review==='template-1')throw new ApiRequestError('The approved template changed. Review it again.',409,null);
        return {...report,revision:4};
      }
      return {};
    });
    await recover('Start from approved template…');
    await activate('Review template start');
    await activate('Start report');
    await screen.findByText('The approved template changed. Review it again.');
    expect(screen.queryByRole('button',{name:'Start report'})).toBeNull();
    await activate('Review template start');
    await activate('Start report');
    await openTools();
    await screen.findByRole('button',{name:'Save report'});
    expect(reviews).toBe(2);
  });

  it('allows reviewed import without any output or usable template, and never offers to replace a nonexistent draft',async()=>{
    const live={...report.live!,internal:false,status:'legacy' as const,migration_required:true,has_retained:false,
      template_unavailable:true,file_name:'',message:'The approved template is unavailable.'};
    setup({...report,revision:0,base_source_id:null,outputs:[],live},route=>{
      if(route==='import-preview')return response;
      if(route==='import-report')return {...report,revision:1,live:{...report.live!,imported_revision:true}};
      return {};
    });
    await screen.findByText(live.message);
    await recover('Review previous report…');
    expect(screen.queryByRole('radio',{name:'Start from the approved template'})).toBeNull();
    expect(screen.getByRole('button',{name:'Find project reports'})).toBeTruthy();
    click('Cancel');
    await recover('Import published report…');
    expect(screen.queryByRole('radio',{name:'Replace current editor version'})).toBeNull();
    expect(commands('inspect-output')).toHaveLength(0);
    const file=new File(['issued'],'issued.docx');
    fireEvent.change(screen.getByLabelText('Published report (.docx)'),{target:{files:[file]}});
    await activate('Review import');
    await screen.findByText('One protected drawing');
    expect(commands('import-report')).toHaveLength(0);
    await activate('Import report');
    await openTools();
    await screen.findByRole('button',{name:'Recover or import…'});
    const data=commands('import-report')[0][1]?.body as FormData;
    expect([data.get('expected_revision'),data.get('replace'),data.get('review'),data.get('file')])
      .toEqual(['0','false','verified',file]);
    expect(commands('adopt-internal')).toHaveLength(0);
    expect(commands('generate')).toHaveLength(0);
  });

  it('keeps older issued evidence out of Editor versions and downloads it through Delivery history',async()=>{
    const version={revision:1,label:'A',file_name:'A.docx',sha256:'aaa',source:'archive',output_id:'original',can_restore:false,issued:true};
    const blob=new Blob(['protected original']);
    vi.mocked(requestBlobResponse).mockResolvedValueOnce({blob,fileName:version.file_name});
    setup({...report,live:{...report.live!,history:[version,{...version,revision:0,issued:false}]}},
      route=>route.endsWith('/delivery/history')?[]:{});
    await openTools();
    await activate('Editor versions');
    expect(screen.queryByText('A.docx')).toBeNull();
    click('Close');
    fireEvent.click(screen.getByText('Delivery history'));
    await activate('Download issued version 1');
    await waitFor(()=>expect(downloadBlob).toHaveBeenCalledWith(blob,version.file_name));
    expect(requestBlobResponse).toHaveBeenCalledWith(root+'/outputs/original/download');
    expect(commands('restore-draft')).toHaveLength(0);
    expect(commands('generate')).toHaveLength(0);
  });

  it('protects issued history and keeps an internal conflict visible when restoring',async()=>{
    const version={revision:1,label:'A',file_name:'A.docx',sha256:'aaa',source:'archive',can_restore:false,issued:true};
    setup({...report,live:{...report.live!,history:[version,{...version,revision:2,can_compare:true,can_restore:true,issued:false}]}},route=>{
      if(route==='compare-version')return {current_revision:3,revision:2,other_changes:false,
        sections:[{id:'purpose',title:'Purpose',change:'changed',before:'Earlier observation',after:'Current observation'}]};
      if(route==='restore-draft')throw new ApiRequestError('Editor version changed. Reload before continuing.',409,{});
      return {};
    });
    await openTools();
    await activate('Editor versions');
    const dialog=within(screen.getByRole('dialog'));
    expect(dialog.getAllByRole('button',{name:'Compare version 2'})).toHaveLength(1);
    expect(dialog.queryByRole('button',{name:'Compare version 1'})).toBeNull();
    expect(dialog.queryByRole('button',{name:'Restore as new editor version'})).toBeNull();
    await activate('Compare version 2');
    const comparison=await screen.findByRole('region',{name:'Editor version comparison'});
    await waitFor(()=>expect(document.activeElement).toBe(within(comparison).getByRole('heading',{level:3})));
    expect(within(comparison).getByText('Earlier observation')).toBeTruthy();
    expect(within(comparison).getByText('Current observation')).toBeTruthy();
    expect(new URL(commands('compare-version')[0][0],'http://localhost').searchParams.toString())
      .toBe('expected_revision=3&revision=2');
    expect(commands('restore-draft')).toHaveLength(0);
    await activate('Restore as new editor version');
    await screen.findByText('Editor version changed. Reload before continuing.');
    expect(JSON.parse(String(commands('restore-draft')[0][1]?.body))).toEqual({expected_revision:3,revision:2});
  });

  it('keeps explicit restoration available for a prior editor version without a comparison',async()=>{
    const version={revision:2,label:'Saved editor version',file_name:'A.docx',sha256:'aaa',source:'archive',
      output_id:'older',can_compare:false,can_restore:true,issued:false};
    setup({...report,live:{...report.live!,imported_revision:true,history:[version]}},route=>{
      if(route==='restore-draft')return {...report,revision:4};
      return {};
    });
    await openTools();
    await activate('Editor versions');
    expect(screen.queryByRole('button',{name:'Compare version 2'})).toBeNull();
    await activate('Review restore of version 2');
    const review=screen.getByRole('region',{name:'Restore review'});
    await waitFor(()=>expect(document.activeElement).toBe(within(review).getByRole('heading')));
    expect(commands('restore-draft')).toHaveLength(0);
    await activate('Restore as new editor version');
    await waitFor(()=>expect(commands('restore-draft')).toHaveLength(1));
    expect(commands('compare-version')).toHaveLength(0);
  });
});
