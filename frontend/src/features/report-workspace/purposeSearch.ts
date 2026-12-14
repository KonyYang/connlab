import { scenarioLabels, variableLabels, type PurposeHistory, type WordingContext, type WordingTemplate } from '../../api/reportWording';
import { templateParts } from './WordingPreview';

export const filters = ['All','Recommended','Templates','History'] as const;
export type Filter = typeof filters[number];
export type Choice = WordingTemplate & {source?:PurposeHistory; copies?:PurposeHistory[]};
const historyFields:Record<string,string> = {
  customer_basis:'Customer requirements',combined_customer_basis:'Customer requirements',thermal_test:'Temperature rise test',
  thermal_subject:'Test subject',general_specification:'Specification',combined_specification:'Specification',
};
export const fieldName = (key:string) => variableLabels[key] ?? historyFields[key] ?? ('Project detail'+(key.match(/\d+$/)?.[0] ? ' '+key.split('_').at(-1) : ''));
export const promptFor = (key:string) => 'Enter '+fieldName(key).toLowerCase();
export const readablePurpose = (text:string) => text.replace(/\{\{([a-z_0-9]+)\}\}/gi,(_,key)=>'['+promptFor(key)+']');

export function searchable(value:string) {
  return value.normalize('NFKC').toLowerCase()
    .replace(/温升|t(?:emperature)?[\s-]*rise/g,'temperature rise')
    .replace(/资格|鉴定/g,'qualification').replace(/接触电阻/g,'contact resistance')
    .replace(/耐压/g,'dielectric').replace(/绝缘电阻/g,'insulation resistance')
    .replace(/客户(?:特殊)?要求/g,'customer').replace(/复测/g,'retest')
    .replace(/[\s_./\\–-]+/g,' ').trim();
}

export function sourceName(source:PurposeHistory) {
  const customer = /Customer/i.test(source.edition) && /-CR\b/i.test(source.location);
  return source.project ? source.project+(customer && !/-CR$/i.test(source.project) ? '-CR' : '') : source.location.split('/').at(-1)!;
}

export function choiceCaption(item:Choice) {
  const source = item.source;
  if (!source) return item.preferred ? 'Preferred template' : 'Template';
  return [source.edition, source.revision && 'Rev '+source.revision].filter(Boolean).join(' · ') || 'Word';
}

function summary(item:Choice,query:string) {
  const words = item.source?.original ?? templateParts(item.text).map(part=>part.value).join('');
  const detail = words.replace(/\s+/g,' ').trim();
  const index = detail.toLowerCase().indexOf(query.toLowerCase().split(/\s+/)[0]);
  const start = Math.max(0,index-28);
  const source = item.source_labels?.[0]?.split('/').at(-1);
  const tag = item.source?.text.includes('{{airflow_limit}}') ? 'Airflow limit · ' :
    item.source && ['spec_customer','customer','section','section_standard'].includes(item.scenario)
      ? scenarioLabels[item.scenario]+' · ' : '';
  return tag+(source ? source+' · ' : '')+(start ? '…' : '')+detail.slice(start);
}

export function purposeChoices(context:WordingContext, history:PurposeHistory[], filter:Filter, query:string, selectedId?:string) {
  const terms = searchable(query).split(' ').filter(Boolean);
  const items:Choice[] = filter==='History' ? [] : [...context.templates];
  if (filter!=='Templates') {
    for (const source of history) {
      items.push({id:source.id,chapter:1,name:sourceName(source),scenario:source.scenario,text:source.text,source});
    }
  }
  const direct = items.flatMap(item=>{
    const {source} = item;
    const metadata = [item.name,scenarioLabels[item.scenario],choiceCaption(item),source?.title,source?.location,
      ...(item.source_labels ?? [])].join(' ');
    const index = searchable([metadata,item.text,source?.original,item.rendered].join(' '));
    if (!terms.every(term=>index.includes(term))) return [];
    const recommended = item.id===context.selected_id || item.scenario===context.scenario;
    if (filter==='Recommended' && !recommended) return [];
    const priority = item.id===context.selected_id ? 4 : item.preferred && recommended ? 3 :
      recommended ? 2 : item.rendered ? 1 : 0;
    return [{item,priority,summary:summary(item,query.trim())}];
  });
  // Related templates can have no product name after redaction. Distinguish
  // these from direct text matches and never infer a source relationship.
  if (filter==='All' && terms.length) {
    const matches = new Set(direct.filter(r=>r.item.source).map(r=>r.item.scenario));
    const seen = new Set(direct.map(r=>r.item.id));
    for (const item of context.templates) {
      if (item.scenario!=='custom' && !seen.has(item.id) && matches.has(item.scenario)) {
        direct.push({item,priority:-1,summary:'Related · '+summary(item,'')});
      }
    }
  }
  const grouped = new Map<string,typeof direct[number]>();
  for (const row of direct) {
    const source = row.item.source;
    const key = source?.project && !source.warnings.length
      ? [source.project,source.revision,source.original.trim()].join('\t') : row.item.id;
    const previous = grouped.get(key);
    if (source && previous?.item.source) {
      if (source.id===selectedId || (previous.item.id!==selectedId && source.edition==='Internal')) {
        row.item.copies = [previous.item.source,...previous.item.copies ?? []];
        grouped.set(key,row);
      } else (previous.item.copies ??= []).push(source);
    } else grouped.set(key,row);
  }
  return [...grouped.values()].sort((a,b)=>b.priority-a.priority ||
    (b.item.last_used ?? '').localeCompare(a.item.last_used ?? '') || (b.item.uses ?? 0)-(a.item.uses ?? 0)
    || Number(b.item.source?.edition==='Internal')-Number(a.item.source?.edition==='Internal'));
}

// Only the server's trusted draft fields can complete a historical sentence.
// A template's authoritative rendering takes precedence over local highlighting.
export function composePurpose(item:Choice, context:WordingContext, manual:Record<string,string>) {
  const values = {...(item.rendered ? context.values : context.draft_values)};
  if (context.basis_review) {
    for (const field of ['specification','test_standard','section','general_specification','combined_specification',
      'customer_basis','combined_customer_basis']) delete values[field];
  }
  if (/AFCI product specification/i.test(item.text) && !/^(?:GS[- ]|AFCI\b)/i.test(values.specification ?? '')) {
    delete values.specification;
  }
  if (manual.thermal_test?.trim() && !values.thermal_subject && !manual.thermal_subject) {
    values.thermal_subject = manual.thermal_test.trim().replace(/\s+test(?:ing)?$/i,'');
  }
  const layout = templateParts(item.text);
  const resolve = (part:typeof layout[number])=>part.key ? values[part.key] : part.value;
  const authoritative = item.rendered ?? item.draft;
  const preview = layout.map(p=>resolve(p) || item.text.slice(p.start,p.end)).join('');
  const useServerText = !!authoritative && authoritative!==preview;
  const parts = templateParts(useServerText ? authoritative! : item.text).map(part=>{
    if (!part.key) return {value:part.value};
    const value = !useServerText && values[part.key];
    return value ? {value,filled:true} : {value:manual[part.key]?.trim() || '['+promptFor(part.key)+']',key:part.key};
  });
  return {parts,text:parts.map(p=>p.value).join(''), pending:parts.some(p=>p.key && !manual[p.key]?.trim())};
}
