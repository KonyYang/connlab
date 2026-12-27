import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {ReportChapter} from '../../api/reportChapters';
import type {PreviewItem,PreviewRequest,ReportPlan} from '../../api/reportPreview';
import {itemChapter} from './reportReceipt';
import {excludedContent} from './receiptContents';
import type {StepLink} from './stepLink';

type Source={request:PreviewRequest; chapters:ReportChapter[]; state:ReportAuthoringState};
export type ReceiptRow={
  appendix?:{id?:string;title:string;siblings:string[]};
  title:string; description:string; chapter?:number; target?:StepLink; status?:string; step?:boolean;
  before?:PreviewItem['word_value']; input?:PreviewItem['draft_value']; previous?:boolean;
  content?:ReturnType<typeof excludedContent>; groupOnly?:boolean; tableHeld?:boolean;
};
export type ReceiptModel=ReturnType<typeof receiptModel>;
const labels=['Header','Purpose','Conclusions','Sample description','Test description',
  'Test methods / requirements','Test results','Equipment','Revision record'];
const descriptions=['Header fields','Purpose text','Conclusion text','Sample text','Test plan',
  'Test methods and requirements','Result photos','Equipment','Revision entry'];
const count=(n:number,unit:string)=>n+' '+unit+(n===1?'':'s');
const key=(row:PreviewItem)=>JSON.stringify([row.group_id,row.row_id,row.step_token]);
const unique=(rows:PreviewItem[])=>[...new Map(rows.map((row,n)=>[
  row.group_id && row.row_id && row.step_token ? key(row):n,row])).values()];
const groupName=(id:string)=>/^group\s/i.test(id)?id:'Group '+id;
const text=(value:unknown)=>typeof value==='string'?value:undefined;

function groupId(item:PreviewItem,{request}:Source) {
  const part=item.index===undefined?undefined:request.chapters[item.index];
  return item.group_id ?? item.result_group?.group_id ?? text(part?.request.group_id);
}

function destination(chapter:number|undefined,group:string|undefined,item:PreviewItem,{state}:Source) {
  const {matrix_id:matrix,steps}=state.context;
  const matches=steps.filter(step=>step.group_id===group && (!item.step_token ||
    (item.step_token===step.step_token && step.row_id===item.row_id)));
  const step=matches[0];
  const target=chapter===6 && matrix && step && (!item.step_token || matches.length===1)
    ? {projectId:state.project_id,matrix,group:step.group_id,row:step.row_id,token:step.step_token}:undefined;
  const label=groupName(step?.group_label || item.result_group?.group_label || group || '');
  return {target,label};
}

function chapterNumbers(item:PreviewItem,src:Source):(number|undefined)[] {
  if(item.kind==='worksheet' || item.step_token || item.kind==='group')return [6];
  if(item.kind==='equipment')return [7];
  if(item.kind==='revision')return [8];
  if(item.affected_chapters?.length)return [...new Set(item.affected_chapters.map(n=>n ?? undefined))];
  if(item.chapter!=null)return [item.chapter];
  if(item.chapter===null && item.chapter_title)return [undefined];
  const id=itemChapter(item,src.request);
  if(id)return [src.chapters.find(ch=>ch.id===id)?.number ?? undefined];
  const input=item.index===undefined?undefined:src.request.chapters[item.index];
  const tables=input?.request.chapters;
  if(input?.kind==='tables' && Array.isArray(tables) && tables.length)
    return tables.map(t=>src.chapters.find(ch=>ch.id===t?.chapter_id)?.number ?? undefined);
  return [undefined];
}

function appendixLocation(item:PreviewItem,src:Source) {
  const id=text(itemChapter(item,src.request));
  const title=item.chapter_title ?? src.chapters.find(ch=>ch.number===null && ch.id===id)?.title;
  if(!title)return;
  const siblings=src.chapters.filter(ch=>ch.number===null && ch.title===title).map(ch=>ch.id);
  return {id,title,siblings};
}

function appendixTitle(appendix:ReceiptRow['appendix']) {
  if(!appendix)return 'Chapter input';
  const {title,id,siblings}=appendix;
  const index=id?siblings.indexOf(id):-1;
  return index<0 || siblings.length<2?title:title+' · '+(index+1)+' of '+siblings.length;
}

function describe(item:PreviewItem,src:Source,chapter?:number):ReceiptRow {
  const appendix=chapter===undefined?appendixLocation(item,src):undefined;
  const group=groupId(item,src);
  const {label,target}=destination(chapter,group,item,src);
  const location=chapter===undefined?appendixTitle(appendix):
    src.chapters.find(ch=>ch.number===chapter)?.title || chapter+'. '+labels[chapter];
  const title=item.step_token ? label+' · Step '+item.step_token
    :location+(group?' · '+label:'')+(item.part==='photos'?' · Photos'+(item.photo_group?' '+item.photo_group:''):'');
  const local=item.step_token && src.request.worksheet.find(row=>key(row)===key(item));
  const input=local ? {result:local.result,comment:local.comment}:item.draft_value;
  const status=item.part==='photos'?'photos':item.status;
  return {chapter,appendix,title,target,status,step:!!item.step_token,description:item.reason || '',before:item.word_value,input,
    previous:item.previous_confirmation};
}

// Combine a table and its notes without mixing groups or turning an excluded gallery into a saved one.
function savedSections(plan:ReportPlan,src:Source) {
  type Section={chapter?:number; group?:string; items:PreviewItem[]};
  const buckets=new Map<string,Section>();
  const resultGroups=new Set(plan.applied.map(item=>groupId(item,src)).filter(Boolean));
  for(const item of plan.applied)for(const n of chapterNumbers(item,src)){
    const group=groupId(item,src) || (n===6 && resultGroups.size===1 ? [...resultGroups][0] : undefined);
    const id=JSON.stringify([n,group,n===undefined?item.chapter_id ?? item.index:null]);
    const current=buckets.get(id) ?? {chapter:n,group,items:[]};
    current.items.push(item);
    buckets.set(id,current);
  }
  return [...buckets.values()].sort((a,b)=>(a.chapter??99)-(b.chapter??99)).map(({chapter:n,group,items})=>{
    const primary=items.find(i=>i.kind!=='notes');
    const note=items.some(i=>i.kind==='notes');
    const {label,target}=destination(n,group,primary ?? items[0],src);
    const appendix=n===undefined?appendixLocation(primary ?? items[0],src):undefined;
    const title=n===undefined?appendixTitle(appendix):src.chapters.find(c=>c.number===n)?.title ?? n+'. '+labels[n];
    let detail=n===undefined?'Report content':descriptions[n] ?? 'Report content';
    if(n===3 && primary?.photo_slot_remap)detail='Sample photos';
    if(n===6 && primary?.final_slot_ids?.length){
      const size=primary.final_slot_ids.length;
      detail=size===2?'Two result photos':count(size,'result photo');
    }
    if(note)detail=!primary?'Notes':detail+(n===3?' and table notes':' and notes');
    return {title,chapter:n,appendix,target,description:detail+(group?' · '+label:'')};
  });
}

export function receiptModel(plan:ReportPlan,request:PreviewRequest,chapters:ReportChapter[],state:ReportAuthoringState) {
  const src={request,chapters,state};
  const applied=savedSections(plan,src);
  const excluded=plan.excluded.flatMap(item=>chapterNumbers(item,src).map(n=>{
    const found=chapters.filter(c=>n===undefined?c.id===itemChapter(item,request):c.number===n);
    const part=item.index===undefined ? undefined:request.chapters[item.index];
    const content=excludedContent(item,found.length===1 ? found[0]:undefined,part);
    return {...describe(item,src,n),content,groupOnly:!!item.photo_group,tableHeld:item.kind==='tables' && !item.block_id};
  }));
  const review=unique(plan.body_review ?? []).map(item=>describe(item,src,6));
  const unchanged=unique([...plan.targets.filter(t=>t.mode==='verify'),...plan.retained.filter(t=>t.status==='written')])
    .map(item=>describe(item,src,6));
  const retained=plan.retained.filter(item=>item.status!=='written')
    .flatMap(item=>chapterNumbers(item,src).map(n=>describe(item,src,n)));
  const changes=unique(plan.targets.filter(t=>t.mode==='write' || t.mode==='replace_manual')).map(item=>{
    const fields=(['result','comment'] as const).flatMap(name=>{
      const before=item[name==='result'?'base_result':'base_comment'],now=item[name];
      return now===undefined || before===now?[]:[{name:name==='result'?'Result':'Comment',before,now}];
    });
    return {...describe(item,src,6),fields};
  });
  const groupNotes=plan.applied.length>0 && plan.applied.every(i=>i.kind==='notes' && groupId(i,src));
  return {applied,groupNotes,excluded,review,unchanged,retained,changes,create:plan.action==='create',
    missing:plan.excluded.length,revision:request.expected_revision,project:state.project_id,matrix:state.context.matrix_id};
}

export function receiptSummary(model:ReceiptModel) {
  const {changes,unchanged,applied,create,missing,groupNotes}=model;
  const parts:string[]=[];
  const clears=changes.flatMap(i=>i.fields).filter(f=>f.before && f.now==='').length;
  if(changes.length)parts.push(count(changes.length,'step')+' updated');
  if(unchanged.length)parts.push(unchanged.length+' unchanged');
  if(clears)parts.push(count(clears,'field')+' cleared within these changes');
  if(applied.length)parts.push(count(applied.length,groupNotes?'group note':'section')+' updated');
  if(!changes.length && applied.length && !create)parts.push('No result cells changed.');
  if(create && !changes.length && !unchanged.length && !missing && !model.review.length &&
      model.retained.every(row=>!row.step || ['blank','suggestion','professional'].includes(row.status ?? '')))parts.push('No results entered.');
  return parts.join(' · ');
}
