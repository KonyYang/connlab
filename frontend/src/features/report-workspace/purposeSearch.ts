import { scenarioLabels, variableLabels, type WordingContext, type WordingTemplate } from '../../api/reportWording';
import { templateParts } from './WordingPreview';

// Older draft copies can still contain placeholder names from historical wording.
const legacyFields:Record<string,string> = {
  customer_basis:'Customer requirements',combined_customer_basis:'Customer requirements',thermal_test:'Temperature rise test',
  thermal_subject:'Test subject',general_specification:'Specification',combined_specification:'Specification',
};
export const fieldName = (key:string) => Object.hasOwn(variableLabels,key) ? variableLabels[key] :
  (Object.hasOwn(legacyFields,key) ? legacyFields[key] : 'Project detail'+(key.match(/\d+$/)?.[0] ? ' '+key.split('_').at(-1) : ''));
export const promptFor = (key:string) => 'Enter '+fieldName(key).toLowerCase();
export const readablePurpose = (text:string) => text.replace(/\{\{([a-z_0-9]+)\}\}/gi,(_,key)=>'['+promptFor(key)+']');

export const inlinePurposeField = /(\[Enter [^\[\]\n]+\])/g;

const thermalTest = /温升|\bt(?:emperature)?[\s-]*rise\b/i;
const aliases = [
  [thermalTest,'temperature rise'], [/资格|鉴定/,'qualification'], [/接触电阻/,'contact resistance'],
  [/耐压/,'dielectric'], [/绝缘电阻/,'insulation resistance'], [/客户(?:特殊)?要求/,'customer'], [/复测/,'retest'],
] as const;

function searchable(value:string) {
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

export function wordingChoices(context:WordingContext,query:string,chapter:1|2) {
  const needle = searchable(query);
  const terms = needle ? needle.split(' ') : [];
  return context.templates.filter(item=>item.chapter===chapter).flatMap(item=>{
    const name = searchable(item.name);
    const wording = templateParts(item.text).map(part=>part.key ? fieldName(part.key) : part.value)
      .join('').replace(/\s+/g,' ').trim().replace(/^this report summarizes (?:the )?/i,'');
    const labels = item.source_labels ?? [];
    const sources = labels.map(searchable);
    const aliases = (item.name_aliases ?? []).map(searchable);
    const index = [name,...aliases,...sources,searchable([scenarioLabels[item.scenario],wording,item.rendered,item.draft].join(' '))].join(' ');
    if (!terms.every(term=>index.includes(term))) return [];
    const sourceIndex = needle ? sources.findIndex(label=>(' '+label+' ').includes(' '+needle+' ')) : -1;
    const summary = sourceIndex>=0 ? labels[sourceIndex].split(/[/\\]/).at(-1) ?? wording : wording;
    // An explicit name or source match takes priority. With an empty search,
    // the current scenario and the chosen template lead the results.
    const relevance = !needle ? 0 : name===needle || aliases.includes(needle) ? 3 : sourceIndex>=0 && /\d/.test(needle) ? 2 : name.includes(needle) ? 1 : 0;
    const fit = item.id===context.selected_id ? 3 : item.scenario===context.scenario ? (item.preferred ? 2 : 1) : 0;
    return [{item,summary,relevance,fit}];
  }).sort((a,b)=>{
    // Keep the eight common conclusion sentences on page one in library order.
    if (chapter===2) return b.relevance-a.relevance;
    return b.relevance-a.relevance || b.fit-a.fit ||
      (b.item.uses ?? 0)-(a.item.uses ?? 0) || (b.item.last_used ?? '').localeCompare(a.item.last_used ?? '');
  });
}

const basisFields = new Set(['specification','test_standard','section','general_specification','combined_specification',
  'customer_basis','combined_customer_basis']);
const measuredAmbientSource = 'Measured ambient temperature at peak · Section 6';
const valueSources:Record<string,string> = {
  group_scope:'Confirmed Matrix',
  max_rise:'Section 6',current:'Section 6',statement:'Section 6',confirmed_scope:'Section 6',
  ambient:measuredAmbientSource,airflow_limit:'Reviewed Section 6 condition',preconditioning:'Reviewed Section 6 condition',
  cutoff_date:'Conclusions review',change:'Conclusions review',retest_scope:'Conclusions review',
};
const neutralAmbient = /\b(?:at|with) an ambient temperature of \{\{ambient\}\}(?=,?\s*(?:\.?\s*$|in accordance with\b|with airflow\b))/i;
const specifiedAmbient = /(?:\b(?:prescribed|specified|nominal|required|shall|maintain(?:ed)?|target|setpoint|no more than|lower than|below|at least|elevated)\b|[<≤>≥])[^,.\n]{0,60}\{\{ambient\}\}|\{\{ambient\}\}\s+(?:elevated|prescribed|specified|nominal|required|setpoint|target)\s+ambient\b/i;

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

type PreviewPart = {value:string; key?:string; filled?:boolean; source?:string; label?:string; prompt?:string;
  unit?:string; punctuation?:string; showUnit?:boolean};
const measurementUnits:Record<string,string> = {max_rise:'°C',ambient:'°C',current:'A',airflow_limit:'m/s'};
const readingNumber = /^(?:[<>≤≥]=?\s*)?[+−-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)$/;

// Keep the comparison sign and all reported digits. Free text, including an
// unexpected unit, must not be silently reinterpreted as a different quantity.
export function withoutUnit(value:string,unit:string) {
  const trimmed = value.trimEnd();
  const suffix = unit==='°C' && trimmed.endsWith('℃') ? '℃' : unit;
  if (!trimmed.endsWith(suffix)) return value;
  const number = trimmed.slice(0,-suffix.length).trimEnd();
  return readingNumber.test(number) ? number : value;
}

function formatMeasurement(part:PreviewPart,unit:string,next?:PreviewPart) {
  part.unit = unit;
  if (part.filled) {
    const number = withoutUnit(part.value,unit);
    if (readingNumber.test(number)) part.value = number+' '+unit;
    else part.showUnit = !/[a-z°℃]/i.test(part.value);
  }
  if (!next || next.key || next.filled) return;
  // Legacy templates sometimes supply the unit in the sentence itself.
  const trailing = next.value.replace(/^[ \t\u00a0]+/,'');
  const suffix = unit==='°C' && trailing.startsWith('℃') ? '℃' : unit;
  if (trailing.startsWith(suffix) && !/^\w/.test(trailing.slice(suffix.length))) {
    next.value = trailing.slice(suffix.length);
  }
}

function keepPunctuation(part:PreviewPart,next?:PreviewPart) {
  if (!next || next.key || next.filled) return;
  const punctuation = next.value.match(/^[,.;:!?%)]+/)?.[0];
  if (punctuation) {
    part.punctuation = punctuation;
    next.value = next.value.slice(punctuation.length);
  }
}

export function composeWording(item:WordingTemplate,context:WordingContext,manual:Record<string,string>) {
  // The backend supplies a complete eligible render or confirmed facts for a draft.
  // Bind those facts to the exact template fields so the preview retains each source.
  const values = {...(context.draft_values ?? (item.rendered && !context.basis_review ? context.values : {}))};
  if (item.chapter===2 && item.scenario!==context.scenario) delete values.statement;
  if (context.basis_review) {
    for (const field of basisFields) delete values[field];
  }
  if (/AFCI product specification/i.test(item.text) && !/^(?:GS[- ]|AFCI\b)/i.test(values.specification ?? '')) {
    delete values.specification;
  }
  // The server can withhold one field for a specific sentence (for example
  // a prescribed ambient in a project with only a measured ambient).
  if (item.chapter===2 && item.draft) {
    for (const part of templateParts(item.draft)) if (part.key) delete values[part.key];
  }
  const notes:string[] = [];
  // A partial scope can qualify the tested items in this particular draft.
  // The project-specific citation must not become fixed template content.
  const source=item.chapter===2 ? item.draft_text ?? item.text : item.text;
  const text = source.includes('{{ambient}}') && (item.chapter===1 || specifiedAmbient.test(source))
    ? ambientPreview(source,values,notes) : source;
  const tokens = templateParts(text);
  const parts = tokens.map((part):PreviewPart=>{
    const key = part.key;
    if (!key) return {value:part.value};
    const label = key==='ambient' && specifiedAmbient.test(text) ? 'Specified ambient temperature' : fieldName(key);
    const automatic = Object.hasOwn(values,key) ? values[key] : undefined;
    if (automatic) {
      const matrixClause = !!values.group_scope && (key==='section' || key==='test_standard');
      return {value:automatic,filled:true,source:matrixClause ? 'Confirmed Matrix' : valueSources[key] ?? 'Basic Information',label};
    }
    const entered = Object.hasOwn(manual,key) ? manual[key].trim() : '';
    const prompt = 'Enter '+label.toLowerCase();
    return {value:entered || '['+prompt+']',key,filled:!!entered,label,prompt};
  });
  if (item.chapter===2) tokens.forEach(({key},index)=>{
    if (!key) return;
    const part=parts[index], next=parts[index+1];
    if (Object.hasOwn(measurementUnits,key)) formatMeasurement(part,measurementUnits[key],next);
    if (part.unit || part.key) keepPunctuation(part,next);
  });
  return {parts,text:parts.map(part=>part.value+(part.punctuation ?? '')).join(''),notes};
}
