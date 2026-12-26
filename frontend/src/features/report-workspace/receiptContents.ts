import type {SampleChapter} from '../../api/reportAuthoring';
import type {ReportChapter,ReportTableChange} from '../../api/reportChapters';
import type {PreviewChapter,PreviewItem} from '../../api/reportPreview';
import type {PhotoPlan} from '../../api/sampleGallery';

const count=(size:number,unit:string)=>size+' '+unit+(size===1?'':'s');

function photos(plan?:PhotoPlan){
  if(!plan)return 'Not verified';
  const all=plan.groups.flatMap(g=>g.photos);
  const captions=plan.groups.flatMap(group=>[group.caption,...group.photos.map(p=>p.caption)]).filter(Boolean);
  return [count(all.length,'photo'),...captions].join(' · ');
}

function tableValues(change:ReportTableChange,chapter:ReportChapter){
  const word:string[]=[],input:string[]=[];
  for(const edit of change.edits ?? []){
    const block=chapter.blocks.find(b=>b.id===edit.id);
    if(block?.kind!=='table')continue;
    const add=(label:string,before:string,after:string)=>{
      word.push(label+' · '+(before || '(empty)'));
      input.push(label+' · '+(after || '(empty)'));
    };
    if(edit.rows){
      // Compare coordinates only. Row insertions and removals do not establish identity.
      const next=edit.rows;
      if(next.length!==block.rows.length || block.rows.some((line,r)=>line.length!==next[r].length)){
        add('Table',count(block.rows.length,'row'),count(next.length,'row'));
      }else block.rows.forEach((line,r)=>line.forEach((value,c)=>{
        if(value!==next[r][c])add((line[0] || 'Row '+(r+1))+' · '+(block.rows[0][c] || 'Column '+(c+1)),value,next[r][c]);
      }));
    }
    if(edit.notes){
      const before=(block.notes ?? []).map(n=>n.text).join('\n'),after=edit.notes.map(n=>n.text).join('\n');
      if(before!==after)add('Notes',before,after);
    }
    if(edit.figures){
      const info=(figures?:typeof edit.figures)=>[count((figures ?? []).flatMap(f=>f.images).length,'photo'),
        ...(figures ?? []).map(f=>f.caption).filter(Boolean)].join(' · ');
      add('Setup',info(block.figures),info(edit.figures));
    }
  }
  if(word.length)return {word:word.join('\n'),input:input.join('\n')};
}

// Capture only the submitted labels and the matching pre-save values. Do not
// retain uploaded files, method image bytes or live editor handles in history.
export function excludedContent(item:PreviewItem,chapter:ReportChapter|undefined,part?:PreviewChapter){
  if(!chapter || !part)return;
  if(part.kind==='tables' && Array.isArray(part.request.chapters)){
    const changes=(part.request.chapters as ReportTableChange[]).filter(c=>c.chapter_id===chapter.id);
    if(changes.length===1)return tableValues(changes[0],chapter);
  }
  if(item.part!=='photos' || part.request.chapter_id!==chapter.id)return;
  const original=part.kind==='sample' ? (chapter as SampleChapter).photo_plan :
    chapter.result_photos?.find(group=>group.group_id===part.request.group_id)?.photo_plan;
  const local=part.request.photo_plan as PhotoPlan|undefined;
  if(local)return {word:photos(original),input:photos(local)};
  if(Array.isArray(part.request.photos))return {word:photos(original),input:count(part.request.photos.length,'photo')};
}
