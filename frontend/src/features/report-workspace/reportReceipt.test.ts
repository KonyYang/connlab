import {describe,expect,it} from 'vitest';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {ReportChapter} from '../../api/reportChapters';
import type {PreviewRequest,ReportPlan} from '../../api/reportPreview';
import type {Draft} from './reportDrafts';
import {relocateDrafts,retainedDrafts} from './reportReceipt';

const before={id:'samples',number:3,blocks:[{id:'p'},{id:'t'}]} as ReportChapter;
const next={revision:2,project_id:'P',live:{status:'current'},outputs:[{output_id:'W2'}]} as ReportAuthoringState;
const request={chapters:[{kind:'sample',request:{chapter_id:'samples'}}]} as unknown as PreviewRequest;
const sample:Draft={
  output:'W',revision:1,chapter:'samples',title:'3. Samples',targetId:'p',
  edits:{p:{id:'p',text:'Accepted'},t:{id:'t',text:''}},methodCells:[],missingPhotos:[],photos:[],
  photoPlan:{groups:[
    {layout:'auto',caption:'Applied',photos:[{source_id:'A',caption:''}]},
    {layout:'auto',caption:'Missing',photos:[{missing_file:'setup.png',caption:''}]},
    {layout:'auto',caption:'Applied too',photos:[{source_id:'B',caption:''}]},
  ]},
};
const saved={id:'new-samples',number:3,blocks:[{id:'t2'}],photo_plan:{groups:[
  {layout:'auto',caption:'Applied',photos:[{slot_id:'p3'}]},
  {layout:'auto',caption:'Applied too',photos:[{slot_id:'p4'}]},
]}} as unknown as ReportChapter;

describe('partial report receipt',()=>{
  it('keeps just the skipped explicit clear and failed gallery, using the written images for the rest',()=>{
    const plan={applied:[{index:0,block_remap:{t:['t2']}}],retained:[],
      excluded:[{index:0,block_id:'t'},{index:0,part:'photos',photo_group:2}]} as unknown as ReportPlan;
    const pending=retainedDrafts({sample},request,plan);
    const result=relocateDrafts(pending,next,[before],[saved],plan)['chapter:new-samples'];
    expect(result.edits).toEqual({t2:{id:'t2',text:''}});
    expect(result.photoPlan?.groups.map(g=>g.photos[0])).toEqual([
      {slot_id:'p3'},{missing_file:'setup.png',caption:''},{slot_id:'p4'},
    ]);
  });
  it('relocates pending table notes when earlier paragraphs were inserted',()=>{
    const table={...sample,photoPlan:undefined,edits:{t:{id:'t',notes:[
      {id:'prior',editable:true,text:'Edited'}, {id:'local-1',editable:true,text:'*LLCR'},
    ]}}};
    const current={...saved,blocks:[{kind:'table',id:'t2',notes:[{id:'current'}]}]} as unknown as ReportChapter;
    const plan={applied:[{block_remap:{t:['t2'],prior:['current']}}]} as unknown as ReportPlan;
    const moved=relocateDrafts({table},next,[before],[current],plan)['chapter:new-samples'];
    expect(moved.edits.t2.notes?.map(n=>n.id)).toEqual(['current','local-1']);
  });
  it('follows every Word photo move for a deferred gallery and refuses a deleted or ambiguous slot',()=>{
    const held={...sample,edits:{},photoPlan:{groups:[{layout:'auto' as const,caption:'Retry',photos:[
      {slot_id:'p1',caption:''},{replaced_slot_id:'p2',missing_file:'check.png',caption:''},
    ]}]}};
    const move=(mapping:Record<string,string>)=>relocateDrafts({held},next,[before],[saved],{
      applied:[{photo_slot_remap:{p1:'m1',p2:'m2'}},{photo_slot_remap:mapping}],
    } as ReportPlan);
    expect(move({m1:'p3',m2:'p4'})['chapter:new-samples'].photoPlan?.groups[0].photos)
      .toMatchObject([{slot_id:'p3'},{replaced_slot_id:'p4',missing_file:'check.png'}]);
    expect(()=>move({m1:'p3'})).toThrow(/identity/);
    expect(()=>move({m1:'p3',m2:'p3'})).toThrow(/identity/);
  });
});
