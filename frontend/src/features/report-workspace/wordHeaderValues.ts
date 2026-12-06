import type {ChapterBlock,ChapterEdit,HeaderSources,ReportHeaderField} from '../../api/reportChapters';

export const projectLabels={report_number:'Report no.',title:'Title',requestor:'Requestor'};
export const isProjectField=(key:string):key is keyof typeof projectLabels=>Object.hasOwn(projectLabels,key);

// Only the server can identify a safe Word paragraph. Never guess from a label or Basic Information.
export function headerTextPlan(header:HeaderSources,blocks:ChapterBlock[],edits:Record<string,ChapterEdit>) {
  const fields=blocks.filter(isHeaderField);
  const inputs=(['title','requestor'] as const).map(key=>{
    const rows=fields.filter(field=>field.header_area==='first' && field.field_key===key);
    const field=rows.length===1 ? rows[0] : undefined;
    const target=field?.editable && !field.linked_field_id && header.editable_word_fields?.[key]===field.id ? field : undefined;
    const invalid=!!target && /[\r\n\t]/.test(edits[target.id]?.text ?? '');
    return {key,rows,target,invalid};
  });
  const unavailable=Object.values(edits).filter(edit=>{
    const field=fields.find(item=>item.id===edit.id);
    if (!field?.editable || field.linked_field_id || field.report_number_alias) return true;
    return isProjectField(field.field_key) && !inputs.some(input=>input.target===field);
  });
  return {inputs,unavailable,blocked:unavailable.length>0 || inputs.some(input=>input.invalid)};
}

const months='Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
const pending='[To be confirmed]';
const empty=/^(?:TBD|\[To be confirmed\]|DDMMMYYYY(?:-DDMMMYYYY)?)?$/i;

export function wordDate(iso:string) {
  if (!iso) return pending;
  const [year,month,day]=iso.split('-');
  return day+'/'+months[Number(month)-1]+'/'+year;
}

// Only round-trip complete, unambiguous dates. Preserve notes and multiple periods as Word text.
export function readDate(text:string):string|null {
  const value=text.trim();
  if (empty.test(value)) return '';
  const named=/^(\d{1,2})[ /.-]?([a-z]{3})[ /.-]?(\d{4})$/i.exec(value);
  let iso=value;
  if (named) {
    const month=months.findIndex(item=>item.toLowerCase()===named[2].toLowerCase())+1;
    iso=[named[3],String(month).padStart(2,'0'),named[1].padStart(2,'0')].join('-');
  }
  if (!/^\d{4}-\d\d-\d\d$/.test(iso)) return null;
  const date=new Date(iso+'T00:00:00Z');
  return Number.isFinite(date.valueOf()) && date.toISOString().startsWith(iso) ? iso : null;
}

export function readRange(text:string):[string,string]|null {
  const single=readDate(text);
  if (single!==null) return [single,single];
  for (const separator of text.matchAll(/\bto\b|[-–—~]/gi)) {
    const left=text.slice(0,separator.index).trim(),right=text.slice(separator.index+separator[0].length).trim();
    if (!left || !right) continue;
    const start=readDate(left),end=readDate(right);
    if (start!==null && end!==null) return [start,end];
  }
  return null;
}

export const wordRange=(start:string,end:string)=>wordDate(start)+' to '+wordDate(end);
export const isHeaderField=(block:ChapterBlock):block is ReportHeaderField=>'header_area' in block;

export function headerDateFeedback(blocks:ChapterBlock[],edits:Record<string,ChapterEdit>) {
  let warning='';
  const fields=blocks.filter(isHeaderField);
  for (const field of fields.filter(item=>item.field_key==='dates_tested')) {
    const reported=fields.find(item=>item.header_variant===field.header_variant && item.field_key==='report_date');
    if (!edits[field.id] && !(reported && edits[reported.id])) continue;
    const range=readRange(edits[field.id]?.text ?? field.text);
    if (!range) continue;
    const [start,end]=range;
    if (edits[field.id] && !!start!==!!end) return {error:'Enter both test dates or clear both.'};
    if (edits[field.id] && start && end && end<start) return {error:'Test end cannot be before test start.'};
    const report=reported && readDate(edits[reported.id]?.text ?? reported.text);
    if (report && end && report<end) warning='The report date is before the test end. Check the dates if this is a final report.';
  }
  return {warning};
}

export function testerNames(text:string) {
  if (/^(?:Name\(s\)|\[To be (?:assigned|confirmed)\])$/i.test(text.trim())) return [];
  const names=text.split(/[,;，；/\r\n]+/).map(item=>item.trim()).filter(Boolean);
  const seen=new Set<string>();
  return names.filter(name=>{
    const key=name.replace(/\s+/g,' ').toLowerCase();
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

export function testerSeparator(original:string) {
  const first=original.match(/[,;，；/\n]/)?.[0];
  return !first || first==='/' ? ' / ' : first==='\n' ? first : first+' ';
}
