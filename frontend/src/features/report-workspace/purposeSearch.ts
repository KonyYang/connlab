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

const thermalTest = /温升|\bt(?:emperature)?[\s-]*rise\b/i;
const aliases = [
  [thermalTest,'temperature rise'], [/资格|鉴定/,'qualification'], [/接触电阻/,'contact resistance'],
  [/耐压/,'dielectric'], [/绝缘电阻/,'insulation resistance'], [/客户(?:特殊)?要求/,'customer'], [/复测/,'retest'],
] as const;

export function searchable(value:string) {
  let normal = value.normalize('NFKC').toLowerCase();
  for (const [pattern,name] of aliases) {
    normal = normal.replace(new RegExp(pattern.source,'gi'),' '+name+' ');
  }
  return normal.replace(/[\s\p{P}]+/gu,' ').trim();
}

const highlightTokens = new RegExp(aliases.map(([pattern])=>pattern.source)
  .concat('[\\p{L}\\p{M}\\p{N}]+').join('|'),'giu');

export function purposeHighlights(text:string,query:string) {
  const terms = new Set(searchable(query).split(' ').filter(term=>term.length>1));
  const parts:{text:string; match:boolean}[] = [];
  let start = 0;
  for (const match of text.matchAll(highlightTokens)) {
    if (!searchable(match[0]).split(' ').some(term=>terms.has(term))) continue;
    const index = match.index!;
    if (index>start) parts.push({text:text.slice(start,index),match:false});
    parts.push({text:match[0],match:true});
    start = index+match[0].length;
  }
  if (start<text.length) parts.push({text:text.slice(start),match:false});
  return parts;
}

export function sourceName(source:PurposeHistory) {
  const customer = /Customer/i.test(source.edition) && /-CR\b/i.test(source.location);
  return source.project ? source.project+(customer && !/-CR$/i.test(source.project) ? '-CR' : '') : source.location.split('/').at(-1)!;
}

export function choiceCaption(item:Choice) {
  const source = item.source;
  if (!source) return item.preferred ? 'Preferred template' : 'Template';
  const editions = new Set([source.edition,...item.copies?.map(copy=>copy.edition) ?? []].filter(Boolean));
  return [[...editions].join(' + '), source.revision && 'Rev '+source.revision].filter(Boolean).join(' · ') || 'Word';
}

const projectId = /(?:^|[^a-z0-9])(?:dl[\s-]*)?(?:(\d{4})[\s-]+)?(\d{2})[\s-]+(\d{3}[a-z]?)(?:[\s-]*cr)?(?![a-z0-9])/i;

function exactProject(source:PurposeHistory,query:string) {
  const target = projectId.exec(query);
  const candidate = projectId.exec(sourceName(source));
  if (!target || !candidate || target[1] && target[1]!==candidate[1]) return false;
  return target[2]===candidate[2] && target[3].toLowerCase()===candidate[3].toLowerCase();
}

const productTerms = /^(?:a|an|the|and|connector|connectors)$/;
function sameProductAndTest(source:PurposeHistory, context:WordingContext) {
  const {product,test_item} = context.draft_values ?? context.values;
  const productTokens = searchable(product ?? '').split(' ').filter(term=>term && !productTerms.test(term));
  if (!productTokens.length || !test_item) return false;
  const document = searchable([source.title,source.location,source.original].join(' '));
  const words = new Set(document.split(' '));
  const currentTest = thermalTest.test(test_item) ? 'temperature rise' :
    searchable(test_item).replace(/\s+test(?:ing)?$/, '');
  return productTokens.every(term=>words.has(term)) &&
    ((' '+document+' ').includes(' '+currentTest+' ') ||
      (!!context.draft_values?.ambient && document.includes('temperature rise')));
}

function summary(item:Choice,query:string) {
  const words = item.source?.original ?? templateParts(item.text).map(part=>part.value).join('');
  const detail = words.replace(/\s+/g,' ').trim().replace(/^this report summarizes (?:the )?/i,'');
  const index = detail.toLowerCase().indexOf(query.toLowerCase().split(/\s+/)[0]);
  const start = item.source ? 0 : Math.max(0,index-28);
  const source = item.source_labels?.[0]?.split('/').at(-1);
  return (source ? source+' · ' : '')+(start ? '…' : '')+detail.slice(start);
}

function comparisonLabel(value?:string) {
  if (!value) return '';
  const normalized = value.toLowerCase();
  if (['at most','up to','≤'].includes(normalized)) return '≤ ';
  if (['at least','≥'].includes(normalized)) return '≥ ';
  return ['above','higher than','>'].includes(normalized) ? '> ' : '< ';
}

function historyConditions(source:PurposeHistory) {
  const text = source.original.replace(/\s+/g,' ');
  // Require each value to be adjacent to its condition. Source text can have
  // other temperatures and speeds with different business meanings.
  const ambientValue = text.match(/\b(?:(elevated|measured|specified) )?ambient(?: temperature)?\s*(?:of\b|at\b|was\b|[:=])?\s*(at most|lower than|less than|up to|below|at least|higher than|above|[<≤>≥])?\s*([-+]?\d+(?:[.,]\d+)?\s*(?:°\s*[CF]|℃|℉))(?!\w)/i);
  const valueAmbient = text.match(/([-+]?\d+(?:[.,]\d+)?\s*(?:°\s*[CF]|℃|℉))\s+(?:(elevated|measured|specified) )?ambient(?: temperature)?\b/i);
  const ambient = ambientValue?.[3] ?? valueAmbient?.[1];
  const qualifier = ambientValue?.[1] ?? valueAmbient?.[2];
  const airflow = text.match(/\bair[\s-]*flow(?: speed)?\s*(?:of\b|at\b|was\b|[:=])?\s*(at most|lower than|less than|up to|below|at least|higher than|above|[<≤>≥])?\s*(\d+(?:[.,]\d+)?)\s*m\s*\/\s*s\b/i);
  const ambientLabel = ambient && (qualifier ? qualifier[0].toUpperCase()+qualifier.slice(1).toLowerCase()+' ambient ' : 'Ambient ')+
    comparisonLabel(ambientValue?.[2])+ambient;
  const airflowLabel = airflow && 'Airflow '+comparisonLabel(airflow[1])+airflow[2]+' m/s';
  const basis = ['spec_customer','customer','section','section_standard'].includes(source.scenario) ? scenarioLabels[source.scenario] : '';
  return [ambientLabel,airflowLabel,basis].filter(Boolean).join(' · ') || undefined;
}

export function purposeChoices(context:WordingContext,history:PurposeHistory[],filter:Filter,query:string,selectedId?:string) {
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
    const related = !!source && sameProductAndTest(source,context);
    if (filter==='Recommended' && !recommended && !related) return [];
    const priority = source && terms.length && exactProject(source,query) ? 6+Number(related) :
      related && terms.length ? 5 : item.id===context.selected_id ? 4 : item.preferred && recommended ? 3 :
        recommended ? 2 : item.rendered ? 1 : 0;
    return [{item,priority,summary:summary(item,query.trim()),detail:source && historyConditions(source)}];
  });
  // Related templates can have no product name after redaction. Distinguish
  // these from direct text matches and never infer a source relationship.
  if (filter==='All' && terms.length) {
    const matches = new Set(direct.filter(r=>r.item.source).map(r=>r.item.scenario));
    const seen = new Set(direct.map(r=>r.item.id));
    for (const item of context.templates) {
      if (item.scenario!=='custom' && !seen.has(item.id) && matches.has(item.scenario)) {
        direct.push({item,priority:-1,summary:'Related · '+summary(item,''),detail:undefined});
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

const basisFields = new Set(['specification','test_standard','section','general_specification','combined_specification',
  'customer_basis','combined_customer_basis']);
const measuredAmbientSource = 'Measured ambient temperature at peak · Section 6';
const valueSources:Record<string,string> = {
  ambient:measuredAmbientSource,airflow_limit:'Reviewed Section 6 condition',preconditioning:'Reviewed Section 6 condition',
  cutoff_date:'Conclusions review',change:'Conclusions review',retest_scope:'Conclusions review',
};
const neutralAmbient = /\b(?:at|with) an ambient temperature of \{\{ambient\}\}(?=,?\s*(?:\.?\s*$|in accordance with\b|with airflow\b))/i;
const specifiedAmbient = /(?:\b(?:prescribed|specified|required|shall|maintain(?:ed)?|target|setpoint|no more than|lower than|below|at least|elevated)\b|[<≤>≥])[^,.\n]{0,60}\{\{ambient\}\}|\{\{ambient\}\}\s+(?:elevated|prescribed|specified|target)\s+ambient\b/i;
const customerTail = /(?:in accordance with|to assess (?:the )?(?:compliance with|conformance to)) \{\{customer_basis\}\}(?=\.?\s*$)/i;

function withMeasuredAmbient(text:string) {
  const measured = text.replace(neutralAmbient,match=>match.replace(/an ambient/i,'a measured ambient'));
  if (!specifiedAmbient.test(text) &&
      !measured.replace(/\bmeasured ambient temperature of \{\{ambient\}\}/gi,'').includes('{{ambient}}')) {
    return measured;
  }
}

export function purposeNeedsAmbientConfirmation(context:WordingContext|undefined) {
  if (!context?.values.ambient) return false;
  const selected = context.templates.find(template=>template.id===context.selected_id);
  return !!selected?.text.includes('{{ambient}}') && !withMeasuredAmbient(selected.text);
}

function ambientPreview(text:string,values:Record<string,string>,notes:string[]) {
  const measured = values.ambient;
  if (!measured) return text;
  const measuredText = withMeasuredAmbient(text);
  if (measuredText) return measuredText;
  delete values.ambient;
  notes.push(measuredAmbientSource+' · '+measured);
  return text;
}

function currentHistoryPattern(text:string,values:Record<string,string>,context:WordingContext) {
  if (text.includes('{{thermal_test}}') && values.ambient && !values.thermal_test) {
    // Purpose receives ambient only from the report's selected, usable temperature-rise result.
    values.thermal_test = 'temperature rise testing';
    values.thermal_subject = 'temperature rise';
  }
  if (text.includes('{{customer_basis}}') && !values.customer_basis && !context.basis_review &&
      !context.reason && context.scenario==='section' && values.section && /^(?:GS[- ]|AFCI\b)/i.test(values.specification ?? '')) {
    return text.replace(customerTail,'in accordance with Section {{section}} of AFCI product specification {{specification}}');
  }
  return text;
}

export function composePurpose(item:Choice,context:WordingContext,manual:Record<string,string>) {
  const values = {...(!item.source && item.rendered ? context.values : context.draft_values)};
  if (context.basis_review) {
    for (const field of basisFields) delete values[field];
  }
  if (/AFCI product specification/i.test(item.text) && !/^(?:GS[- ]|AFCI\b)/i.test(values.specification ?? '')) {
    delete values.specification;
  }
  const notes:string[] = [];
  const pattern = item.source ? currentHistoryPattern(item.text,values,context) : item.text;
  const hasAmbient = pattern.includes('{{ambient}}');
  const text = hasAmbient ? ambientPreview(pattern,values,notes) : pattern;
  const template = templateParts(text);
  const authoritative = !item.source && !hasAmbient &&
    (context.basis_review ? item.draft : item.rendered ?? item.draft);
  const preview = template.map(part=>part.key ? values[part.key] || text.slice(part.start,part.end) : part.value).join('');
  // Keep server-approved wording unless the preview needs to distinguish or withhold a condition.
  const useServerText = !!authoritative && authoritative!==preview;
  const linkedSubject = manual.thermal_test?.trim().replace(/\s+test(?:ing)?$/i,'');
  const layout = useServerText ? templateParts(authoritative) : template;
  const parts:{value:string; key?:string; filled?:boolean; source?:string; label?:string; prompt?:string}[] = layout.map(part=>{
    const key = part.key;
    if (!key) return {value:part.value};
    const value = !useServerText && values[key];
    if (value) {
      const fromResult = item.source && (key==='thermal_test' || key==='thermal_subject') && !context.draft_values?.[key];
      const source = valueSources[key] ?? (fromResult ? 'Temperature-rise result · Section 6' : 'Basic Information');
      return {value,filled:true,source};
    }
    if (key==='thermal_subject' && !manual[key]?.trim() && linkedSubject) {
      return {value:linkedSubject,filled:true,source:'From the test name entered above'};
    }
    const label = key==='ambient' && specifiedAmbient.test(text) ? 'Specified ambient temperature' : undefined;
    const prompt = label ? 'Enter specified ambient temperature' : promptFor(key);
    return {value:manual[key]?.trim() || '['+prompt+']',key,filled:!!manual[key]?.trim(),label,prompt};
  });
  return {parts,text:parts.map(p=>p.value).join(''),pending:parts.some(p=>p.key && !p.filled),notes};
}
