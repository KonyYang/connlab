import {cleanup,fireEvent,render,screen,within} from '@testing-library/react';
import {afterEach,expect,it,vi} from 'vitest';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {ReportChapter} from '../../api/reportChapters';
import type {PreviewRequest,ReportPlan} from '../../api/reportPreview';
import {ReceiptDetails} from './ReportReceiptDetails';
import {receiptModel, receiptSummary} from './receiptModel';

const s1={group_id:'G',row_id:'a',step_token:'1'};
const s2={group_id:'G',row_id:'b',step_token:'2'};
const s3={group_id:'G',row_id:'c',step_token:'3'};
const state={project_id:'P',context:{matrix_id:'M',steps:[s1,s2,s3].map(x=>({...x,group_label:'1'}))}} as ReportAuthoringState;
const chapters=['Header','Purpose','Conclusions','Sample description','Test description','Test methods / requirements','Test results','Equipment','Revision record']
  .map((title,number)=>({number,id:'old'+number,title:number+'. '+title,blocks:[]})) as ReportChapter[];
const latest=chapters.map(ch=>({...ch,id:'new'+ch.number}));
const request={chapters:[
  {kind:'tables',request:{chapters:[{chapter_id:'old4'},{chapter_id:'old5'}]}},
  {kind:'group',request:{chapter_id:'old6',group_id:'G'}},
  {kind:'notes',request:{chapter_id:'old6',group_id:'G'}},
  {kind:'notes',request:{chapter_id:'old7'}},
  {kind:'notes',request:{chapter_id:'old3'}},
],worksheet:[]} as PreviewRequest;
const plan={
  action:'update',status:'partial',word_changed:true,warnings:[],targets:[],retained:[],
  applied:[{kind:'tables',index:0,part:'old4',chapter:4},{kind:'notes',chapter:6,index:2},
    {kind:'revision',chapter:8},{kind:'equipment'},{kind:'notes',chapter:7,index:3},
    {kind:'group',index:1,chapter:6,final_slot_ids:['A','B']},
    {kind:'sample',chapter:3},{kind:'notes',chapter:3,index:4},
    ...[2,0,1].map(chapter=>({kind:'chapter',chapter}))],
  excluded:[{...s3,kind:'worksheet',status:'figure_pending',reason:'Check reference',
    word_value:{result:'Before',comment:'Pass'},draft_value:{result:'After',comment:'Fail'}},
    {kind:'sample',chapter:3,part:'photos',reason:'Check photos'},
    {kind:'tables',part:'old5',index:0,reason:'Check method'}],
} as ReportPlan;
afterEach(cleanup);
it.each([true,false])('binds excluded objects and non-consecutive chapter receipts to actual destinations (preview %s)',preview=>{
  const jump=vi.fn();
  const data=receiptModel(plan,request,chapters,state);
  render(<ReceiptDetails data={data} preview={preview} state={state} chapters={latest} navigate={jump}/>);
  expect(screen.getByText(preview?'Proposed sections':'Saved content')).toBeTruthy();
  expect(screen.getByText('Before')).toBeTruthy();
  expect(screen.getByText('After')).toBeTruthy();
  const descriptions=['Header fields','Purpose text','Conclusion text','Sample text and table notes',
    'Test plan','Two result photos and notes · Group 1','Equipment and notes','Revision entry'];
  for(const [i,n] of [0,1,2,3,4,6,7,8].entries()){
    const row=screen.getByText(descriptions[i]).closest('li')!;
    expect(within(row).getByText(chapters[n].title)).toBeTruthy();
    fireEvent.click(within(row).getByRole('button',{name:'Go to'}));
    expect(jump.mock.lastCall?.[0]).toBe('new'+n);
  }
  fireEvent.click(screen.getByRole('button',{name:'Review step'}));
  expect(jump.mock.lastCall).toEqual(['new6',{projectId:'P',matrix:'M',group:'G',row:'c',token:'3'}]);
  fireEvent.click(screen.getByRole('button',{name:'Review source'}));
  expect(jump.mock.lastCall?.[0]).toBe('new5');
});
it('reports a blank creation with empty professional rows, never with original or unreadable wording',()=>{
  const blank:ReportPlan={...plan,action:'create',targets:[],applied:[],excluded:[],body_review:[],
    retained:[{...s1,status:'blank'},{...s2,status:'suggestion'},{...s3,status:'professional'}]};
  expect(receiptSummary(receiptModel(blank,request,chapters,state))).toBe('No results entered.');
  for (const status of ['unverified','original']) {
    const held={...blank,retained:[{...s3,status}]};
    expect(receiptSummary(receiptModel(held,request,chapters,state))).not.toContain('No results entered.');
  }
});
it('counts changed steps separately from verified originals, clears and distinct review identities',()=>{
  const p={...plan,applied:[],excluded:[],
    targets:[{...s1,mode:'write',base_result:'Initial',base_comment:'Pass',result:'',comment:'Pass'},
      {...s2,mode:'verify'}, {...s3,mode:'write',base_result:'',result:'After',comment:'Fail'}],
    retained:[{...s2,status:'written'}, {...s1,status:'professional'}],
    body_review:[s1,s3,s1]};
  const model=receiptModel(p,request,chapters,state);
  expect(receiptSummary(model)).toBe('2 steps updated · 1 unchanged · 1 field cleared within these changes');
  expect(model.review).toHaveLength(2);
  render(<ReceiptDetails data={model} state={state} chapters={latest}/>);
  expect(screen.getAllByText('Cleared')).toHaveLength(1);
  expect(screen.getByText('Completeness · 1 retained')).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
});
