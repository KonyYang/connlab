import type {ReportAuthoringState,SampleChapter} from '../../api/reportAuthoring';
import type {ReportChapter} from '../../api/reportChapters';
import type {PreviewItem,PreviewRequest,ReportPlan} from '../../api/reportPreview';
import type {PhotoPlan} from '../../api/sampleGallery';
import {keyFor,type Draft,type Drafts} from './reportDrafts';
import {purposeSessionKey} from './purposeSession';

function inputIndex(draft:Draft,request:PreviewRequest) {
  return request.chapters.findIndex(({kind,request:part})=>{
    if (draft.notes) return kind==='notes' && part.chapter_id===draft.chapter && part.group_id===draft.notes.group_id;
    if (draft.table) return kind==='tables';
    if (draft.initial) return kind==='revision';
    if (draft.photoGroup) return kind==='group' && part.group_id===draft.photoGroup.id;
    return (kind==='chapter'||kind==='sample') && part.chapter_id===draft.chapter;
  });
}

// One sample request can own text, a grid and several galleries. An index alone
// never proves every part was accepted. Resolve exclusions before clearing inputs.
export function retainedDrafts(entries:Drafts,request:PreviewRequest,plan:ReportPlan) {
  const remaining:Drafts={};
  for (const [key,draft] of Object.entries(entries)) {
    const index=inputIndex(draft,request);
    const matches=(item:PreviewItem)=>index>=0 && item.index===index &&
      (!draft.table || !item.part || item.part===draft.chapter);
    const held=plan.excluded.filter(matches);
    const accepted=plan.applied.some(matches) || plan.retained.some(item=>matches(item) && item.status==='unchanged' && !item.block_id);
    if (!accepted || held.some(item=>!item.block_id && item.part!=='photos')) {
      remaining[key]=draft;
      continue;
    }
    if (!held.length) continue;
    const heldPhotos=held.filter(item=>item.part==='photos');
    const edits=Object.fromEntries(Object.entries(draft.edits).filter(([id])=>held.some(item=>item.block_id===id)));
    remaining[key]={...draft,edits,methodCells:draft.methodCells.filter(c=>!!edits[c.origin.block_id]),
      photos:heldPhotos.length?draft.photos:[],photoPlan:heldPhotos.length?draft.photoPlan:undefined,
      missingPhotos:heldPhotos.length?draft.missingPhotos:[],heldGroups:heldPhotos.every(p=>p.photo_group)
        ?heldPhotos.map(p=>p.photo_group!):undefined};
  }
  return remaining;
}

function mergePhotos(draft:Draft,plan:ReportPlan,base?:PhotoPlan) {
  if (!draft.photoPlan) return;
  if (!base) throw new Error('Review the previous photo positions.');
  const slots=base.groups.flatMap(g=>g.photos.map(p=>p.slot_id));
  const claimed=new Set<string>();
  function match(id?:string) {
    if (!id) return;
    let current=id;
    for (const action of plan.applied) {
      const mapping=action.photo_slot_remap;
      if (!mapping) continue;
      current=mapping[current];
      if (!current || Object.values(mapping).filter(next=>next===current).length!==1)
        throw new Error('Review the previous photo identity.');
    }
    if (claimed.has(current) || slots.filter(slot=>slot===current).length!==1)
      throw new Error('Review the previous photo location.');
    claimed.add(current);
    return current;
  }
  const previous={...base,groups:draft.photoPlan.groups.map((group,i)=>{
    if (draft.heldGroups?.length && !draft.heldGroups.includes(i+1)) return group;
    return {...group,photos:group.photos.map(photo=>({...photo,
      slot_id:match(photo.slot_id),replaced_slot_id:match(photo.replaced_slot_id)}))};
  })};
  if (!draft.heldGroups?.length) return previous;
  const groups=[...base.groups];
  const before=previous.groups.filter(group=>group.photos.length);
  for (const number of [...new Set(draft.heldGroups)].sort((a,b)=>a-b)) {
    const held=before[number-1];
    if (!held || number>groups.length+1) throw new Error('Review the previous photo positions.');
    const slots=held.photos.map(p=>p.slot_id || p.replaced_slot_id).filter(Boolean);
    if (!slots.length) groups.splice(number-1,0,held);
    else {
      const saved=groups[number-1];
      if (!saved || saved.photos.length!==slots.length || held.photos.length!==slots.length ||
          saved.photos.some((p,i)=>p.slot_id!==slots[i]))
        throw new Error('Review the original photo group.');
      groups[number-1]=held;
    }
  }
  return {...base,groups};
}

export function relocateDrafts(remaining:Drafts,next:ReportAuthoringState,
    before:ReportChapter[],after:ReportChapter[],plan:ReportPlan) {
  const result:Drafts={};
  const output=next.outputs.at(-1)!;
  for (const draft of Object.values(remaining)) {
    const old=before.find(c=>c.id===draft.chapter);
    const found=old && after.filter(c=>c.number===old.number && (old.number!==null || c.title===old.title));
    if(old?.number===null && before.filter(c=>c.number===null && c.title===old.title).length!==1)
      throw new Error('Review the earlier appendix before applying edits.');
    if (!found || found.length!==1) throw new Error('Check the previous chapter heading.');
    const chapter=found[0];
    const remap=(id:string,children?:{id:string}[])=>{
      let key=id;
      for (const item of plan.applied) {
        const ids=item.block_remap?.[key];
        if (ids) key=ids.length===1?ids[0]:'';
      }
      if (!key || !(children ?? chapter.blocks).some(b=>b.id===key)) throw new Error('Review the earlier block before applying edits.');
      return key;
    };
    const edits=Object.fromEntries(Object.values(draft.edits).map(edit=>{
      const id=remap(edit.id);
      const table=chapter.blocks.find(b=>b.id===id);
      const moved={...edit,id};
      if (table?.kind==='table') {
        const follow=<T extends {id:string}>(item:T,children:{id:string}[]=[])=>item.id.startsWith('local-')
          ?item:{...item,id:remap(item.id,children)};
        if (edit.notes) moved.notes=edit.notes.map(note=>follow(note,table.notes));
        if (edit.figures) moved.figures=edit.figures.map(figure=>follow(figure,table.figures));
      }
      return [id,moved];
    }));
    const photos=draft.photoGroup?chapter.result_photos?.find(g=>g.group_id===draft.photoGroup?.id)?.photo_plan:(chapter as SampleChapter).photo_plan;
    const key=keyFor({...draft,chapter:chapter.id});
    result[key]={...draft,chapter:chapter.id,revision:next.revision,output:output.output_id,
      liveWord:next.live?.status==='current',edits,photoPlan:mergePhotos(draft,plan,photos),heldGroups:undefined,
      methodCells:draft.methodCells.map(cell=>({...cell,origin:{...cell.origin,block_id:remap(cell.origin.block_id)}})),
      purposeKey:draft.purposeKey?purposeSessionKey(next.project_id,output,next.revision,chapter.id):undefined};
  }
  return result;
}

export function itemChapter(item:PreviewItem,request:PreviewRequest) {
  if (item.chapter_id) return item.chapter_id;
  if (item.part && item.part!=='photos') return item.part;
  const input=item.index!==undefined?request.chapters[item.index]:undefined;
  const tables=input?.request.chapters;
  if (input?.kind==='tables' && Array.isArray(tables) && tables.length===1) return tables[0]?.chapter_id;
  return input?.request.chapter_id;
}

export function itemLocation(item:PreviewItem,request:PreviewRequest,chapters:ReportChapter[],state:ReportAuthoringState) {
  const input=item.index!==undefined ?request.chapters[item.index]:undefined;
  const group=item.group_id ?? input?.request.group_id;
  if (group) {
    const label=state.context.steps.find(step=>step.group_id===group)?.group_label || '';
    const title=label?(/^group\s/i.test(label)?label:'Group '+label):'6. Test results';
    if (input?.kind==='notes') return title+' · Notes';
    return title+(item.step_token?' · Step '+item.step_token:' · Photos'+(item.photo_group?' '+item.photo_group:''));
  }
  const id=itemChapter(item,request);
  const title=item.chapter_title ?? chapters.find(c=>c.id===id)?.title ?? (item.kind==='equipment'?'7. Equipment':
    item.kind==='revision'?'8. Revision record':item.kind==='tables'?'4–5. Tables':'Chapter input');
  return title+(item.photo_group?' · Photos '+item.photo_group:'');
}
