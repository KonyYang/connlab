import {cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {afterEach, expect, it, vi} from 'vitest';
import {requestJson,requestBlobResponse} from '../../api/client';
import {scanReports, conclusionTemplates, type Progress} from '../../api/reportWordingLibrary';
import {ArchivedPurposeTemplates} from './ArchivedPurposeTemplates';
import {WordingManager} from './WordingManager';

vi.mock('../../api/client',()=>({requestJson:vi.fn(),requestBlobResponse:vi.fn()}));
const request = vi.mocked(requestJson);
const input = {name:'Qualification',scenario:'qualification',text:'Evaluate {{product}} to {{specification}}.'};
const item = {...input,id:'a',chapter:1,history:[],version:1,status:'available',uses:4,last_used:'2026-12-10',
  sources:[{label:'DL-2026-07-001 · Internal · Rev A'}]};
const section = {...input,chapter:1,original:'Evaluate X to Y.',warnings:[],paragraphs:[{id:'p',text:'Evaluate X to Y.'}]};
const first = {location:'2025/Old Report.docx',label:'DL-2025-07-010 · Internal · Rev A',digest:'a'.repeat(64),
  chapters:[section],reused:true};

afterEach(()=>{ cleanup(); request.mockReset(); vi.unstubAllGlobals(); });

function open() {
  const onChange = vi.fn(), onPreview=vi.fn(), onClose=vi.fn();
  request.mockResolvedValueOnce([item]);
  const view = render(<WordingManager projectId="P1" chapter={1} onClose={onClose} onPreview={onPreview} onChange={onChange}/>);
  return {onChange,onPreview,onClose,view};
}

it('finds templates by source, changes the preferred series and previews without applying it',async ()=>{
  const {onChange,onPreview} = open();
  await screen.findByRole('button',{name:'Set preferred'});
  const filter = screen.getByRole('searchbox');
  fireEvent.change(filter,{target:{value:'Unknown'}});
  expect(screen.queryByRole('button',{name:'Set preferred'})).toBeNull();
  fireEvent.change(filter,{target:{value:'DL-2026-07-001'}});
  request.mockResolvedValueOnce({...item,preferred:true}).mockResolvedValueOnce([{...item,preferred:true}]);
  fireEvent.click(screen.getByRole('button',{name:'Set preferred'}));
  await screen.findByRole('button',{name:'Clear preference'});
  expect(request.mock.calls[1][0]).toMatch(/wording\/a\/status$/);
  expect(JSON.parse(request.mock.calls[1][1]?.body as string)).toEqual({chapter:1,action:'prefer'});
  expect(onChange).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button',{name:'Preview in project'}));
  expect(onPreview).toHaveBeenCalledWith('a');
});

it('preserves the edited text on version conflict and supports cancellation',async ()=>{
  const {onChange}=open();
  fireEvent.click(await screen.findByRole('button',{name:'Edit'}));
  fireEvent.change(screen.getByLabelText('Reusable text'),{target:{value:'Revised draft'}});
  request.mockRejectedValueOnce(new Error('This template changed.'));
  fireEvent.click(screen.getByRole('button',{name:'Save as version 2'}));
  await screen.findByRole('alert');
  expect((screen.getByLabelText('Reusable text') as HTMLTextAreaElement).value).toBe('Revised draft');
  expect(JSON.parse(request.mock.calls[1][1]?.body as string).version_of).toBe('a');
  fireEvent.click(screen.getByRole('button',{name:'Cancel'}));
  expect(onChange).not.toHaveBeenCalled();
});

function fakeFile(name:string, location?:string) {
  const f = new File(['docx'], name);
  Object.defineProperty(f,'arrayBuffer',{value:()=>Promise.resolve(new Uint8Array(1).buffer)});
  Object.defineProperty(f,'webkitRelativePath',{value:location ?? ''});
  return f;
}

it('uses relative names, uploads only new Word reports and groups clean matching sources',async ()=>{
  vi.stubGlobal('crypto',{subtle:{digest:async ()=>new Uint8Array(32).buffer}});
  const {view,onChange}=open();
  await screen.findByRole('button',{name:'Edit'});
  fireEvent.click(screen.getByRole('button',{name:/Import reports/}));
  const folder = view.container.querySelector<HTMLInputElement>('input[webkitdirectory]')!;
  expect(folder).not.toBeNull();
  const second = {...first,digest:'b'.repeat(64),location:'2026/P2/Report.docx',reused:false};
  request.mockResolvedValueOnce([first,null]).mockResolvedValueOnce([second]);
  fireEvent.change(folder,{target:{files:[
    fakeFile('Old Report.docx',first.location), fakeFile('Report.docx',second.location),
    fakeFile('Application Form.docx'), fakeFile('~$lock.docx'),fakeFile('Matrix.xlsx'),fakeFile('Appendix A.docx')
  ]}});
  const keep = await screen.findByRole('button',{name:'Keep 2 matching sources'});
  expect(screen.getByText(/1 unchanged · 4 skipped/)).toBeTruthy();
  const upload = request.mock.calls.find(call=>call[0].endsWith('/inspect'))![1]?.body as FormData;
  expect(upload.getAll('locations')).toEqual([second.location]);
  expect(upload.getAll('files')).toHaveLength(1);
  request.mockResolvedValueOnce(item);
  fireEvent.click(keep);
  await waitFor(()=>expect(onChange).toHaveBeenCalledOnce());
  expect(JSON.parse(request.mock.calls.at(-1)![1]?.body as string)).toEqual({
    chapter:1,digests:[first.digest,second.digest],candidate:input
  });
  expect(screen.getByText(/0 to review/)).toBeTruthy();
});

it('refreshes the template search when a scan links an exact source and queues other wording for review',async()=>{
  vi.stubGlobal('crypto',{});
  const {view,onChange} = open();
  fireEvent.click(await screen.findByRole('button',{name:/Import reports/}));
  const files = view.container.querySelector<HTMLInputElement>('input[accept=".docx"]')!;
  const linked = {...first,reused:false,purpose_linked:true,chapters:[{...section,reviewed:true}]};
  const pending = {...first,reused:false,digest:'b'.repeat(64),location:'New Report.docx',
    label:'DL-2026-07-011 · Internal · Rev A'};
  request.mockResolvedValueOnce([linked,pending]);
  fireEvent.change(files,{target:{files:[fakeFile('Old Report.docx'),fakeFile('New Report.docx')]}});
  await screen.findByText(/1 linked to existing Purpose templates/);
  expect(screen.getByText(/1 to review/)).toBeTruthy();
  expect(screen.queryByRole('button',{name:/DL-2025-07-010/})).toBeNull();
  expect(screen.getByRole('button',{name:/DL-2026-07-011/})).toBeTruthy();
  await waitFor(()=>expect(onChange).toHaveBeenCalledOnce());
  expect(request.mock.calls.some(([url])=>url.endsWith('/review'))).toBe(false);
});

it('reports an unreadable file and continues after a full 20-report batch',async ()=>{
  vi.stubGlobal('crypto',{});
  const files = Array.from({length:21},(_,n)=>fakeFile('Report '+n+'.docx'));
  request.mockResolvedValueOnce([{location:'Report 0.docx',error:'Unreadable'}]).mockResolvedValueOnce([first]);
  const updates:Progress[]=[];
  await scanReports('P1',files,new AbortController().signal,value=>updates.push(value));
  expect(request.mock.calls.map(call=>(call[1]?.body as FormData).getAll('files').length)).toEqual([20,1]);
  expect(updates.at(-1)).toMatchObject({processed:21,failures:['Report 0.docx · Unreadable'],reports:[first]});
});

it('distinguishes proposed entries from language with reviewed historical sources',async ()=>{
  request.mockResolvedValueOnce([{...item,id:'seed-p01'}, {...item,id:'seed-p-retest',name:'Retest',scenario:'retest'}]);
  render(<WordingManager projectId="P1" chapter={1} onChange={vi.fn()} onClose={vi.fn()}/>);
  await screen.findByText(/Adapted from reviewed historical reports/);
  fireEvent.click(screen.getByRole('button',{name:/Retest/}));
  expect(screen.getByText(/Proposed wording · no historical source/)).toBeTruthy();
});

it('keeps archived and older Purpose entries recoverable outside the active list',async()=>{
  const archived = {...item,status:'archived'};
  const candidate = {...item,id:'b',name:'Older wording',status:'candidate',legacy:true};
  request.mockResolvedValueOnce([archived,candidate]).mockResolvedValueOnce({...archived,status:'available'})
    .mockResolvedValueOnce([candidate]);
  const changed = vi.fn();
  render(<ArchivedPurposeTemplates projectId="P1" changed={changed}/>);
  fireEvent.click(await screen.findByText(archived.name));
  fireEvent.click(screen.getByRole('button',{name:'Restore '+archived.name}));
  await waitFor(()=>expect(screen.queryByText(archived.name)).toBeNull());
  expect(changed).toHaveBeenCalledOnce();
  expect(JSON.parse(request.mock.calls[1][1]?.body as string)).toEqual({chapter:1,action:'restore'});
  fireEvent.click(screen.getByText(candidate.name));
  request.mockResolvedValueOnce({...candidate,name:candidate.name,warnings:[]});
  fireEvent.click(screen.getByRole('button',{name:'Review '+candidate.name}));
  expect(screen.getByRole('dialog',{name:'Edit template'})).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Cancel'}));
  expect(request.mock.calls.filter(([url])=>url.endsWith('/status'))).toHaveLength(1);
});

it('keeps chapter 2 library transfers scoped to the conclusion endpoints and the selected file',async()=>{
  const file=new File(['{}'],'Conclusions.json');
  const prefix='/api/projects/AC%2F01/report-workspace/authoring/wording/conclusion-templates';
  await conclusionTemplates.download('AC/01');
  await conclusionTemplates.preview('AC/01',file);
  await conclusionTemplates.upload('AC/01',file,'first-scan');
  expect(requestBlobResponse).toHaveBeenCalledWith(prefix+'/export');
  expect(request.mock.calls.map(([url])=>url)).toEqual([prefix+'/preview',prefix+'/import']);
  const [preview,imported]=request.mock.calls.map(([,options])=>options?.body as FormData);
  expect(preview.get('file')).toBe(file);
  expect(preview.has('token')).toBe(false);
  expect(imported.get('file')).toBe(file);
  expect(imported.get('token')).toBe('first-scan');
});

it('offers only archived Conclusions in the chapter 2 recovery tool',async()=>{
  const archived={...item,status:'archived'};
  const second={...archived,id:'c2',name:'Samples · Short',chapter:2};
  request.mockResolvedValueOnce([archived,second]).mockResolvedValueOnce({...second,status:'available'})
    .mockResolvedValueOnce([]);
  const changed=vi.fn();
  render(<ArchivedPurposeTemplates projectId="P1" chapter={2} changed={changed}/>);
  fireEvent.click(await screen.findByText(second.name));
  expect(screen.queryByText(item.name)).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Restore '+second.name}));
  await waitFor(()=>expect(changed).toHaveBeenCalledOnce());
  expect(request.mock.calls[0][0]).toMatch(/manage\?chapter=2$/);
  expect(JSON.parse(request.mock.calls[1][1]?.body as string)).toEqual({chapter:2,action:'restore'});
});
