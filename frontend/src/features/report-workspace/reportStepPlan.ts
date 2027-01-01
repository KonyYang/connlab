import type {PlanGroup,PlanStep,ReportEdition,ReportStepPlan,StepChange,StepFields} from '../../api/reportStepPlan';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {WorksheetIdentity} from '../../api/resultsWorksheet';

export type PlanItem={group:PlanGroup;step:PlanStep};
export const groupName=(group:PlanGroup)=>/^group\b/i.test(group.label)?group.label:'Group '+group.label;
// Only labels use the display number. Requests and deep links always keep the original Matrix token.
export const stepNumber=(step:{token:string;display_number?:string})=>step.display_number ?? step.token;
export const stepName=({group,step}:PlanItem)=>groupName(group)+' · Step '+stepNumber(step);
export const groupLabel=(name:string)=>name.replace(/^group\s*#?\s*/i,'').trim().toLowerCase();
export const clean=(name:string)=>(name||'').replace(/\s+/g,' ').trim();
export const emptyFields:StepFields={test:'',method:'',condition:'',requirement:'',description:''};
export function copiedFields(source:StepFields & {samples?:string}) {
  const fields={...stepFields(source),...(source.samples && {samples:source.samples})};
  const omitted:string[]=[];
  // Free-text figure numbers are document-specific. Don't renumber them or
  // silently carry the old citation to an unrelated step.
  for (const key of Object.keys(fields) as (keyof typeof fields)[]) {
    if (/\b(?:fig(?:ure)?s?|tables?|charts?|graphs?)\.?\s*#?\s*\d|[图表]\s*\d/i.test(fields[key] ?? '')) {
      omitted.push(key);
      fields[key]='';
    }
  }
  return {fields,omitted};
}
type ChapterBasis={matrix_id?:string;revision?:number};
export type PlanOrigin=
  | {kind:'step';step:WorksheetIdentity;action:StepChange['action'];copy?:boolean;revision:number;position?:number}
  | ChapterBasis & {kind:'sequence';label:string;test:string;index:number;original:string;typed?:string}
  | ChapterBasis & {kind:'method';row:string[];index:number;currentGroup?:string;typed?:Partial<StepFields>};
export type ApplyPlan=(next:ReportStepPlan,report?:ReportAuthoringState)=>void;
export function editionOf(plan:ReportStepPlan):ReportEdition|undefined {
  const {report_revision,report_output_id}=plan;
  if(report_revision===undefined && report_output_id===undefined) return;
  if(report_revision===undefined || !report_output_id) throw new Error('The report identity is incomplete. Reopen the report.');
  return {report_revision,report_output_id};
}
export function checkPlan(plan:ReportStepPlan,matrix:string,origin:PlanOrigin,report?:ReportEdition) {
  if (plan.matrix_id!==matrix || origin.revision!==undefined && plan.revision!==origin.revision ||
      origin.kind!=='step' && origin.matrix_id!==undefined && origin.matrix_id!==matrix)
    throw new Error('The Matrix changed. Reopen this step from the current report before making a change.');
  const edition=editionOf(plan);
  if (edition && (edition.report_revision!==report?.report_revision || edition.report_output_id!==report.report_output_id))
    throw new Error('The report changed. Review the current report before editing its plan.');
}
export type PlanSelection={
  group:PlanGroup;step?:PlanStep;source?:PlanStep;matches:PlanStep[];action:StepChange['action'];
  position?:number;related?:PlanItem[];unscoped?:boolean;hint?:string;
};

function one<T>(list:T[],reason:string) {
  if (list.length!==1) throw new Error(reason);
  return list[0];
}
const mismatch='This report row does not match one current Matrix row. Keep the wording or open Matrix to review it.';
export function locatePlanStep(plan:ReportStepPlan,origin:PlanOrigin):PlanSelection {
  const {groups}=plan;
  if (origin.kind==='step') {
    const group=one(groups.filter(g=>g.id===origin.step.group_id),mismatch);
    const step=one(group.steps.filter(s=>s.row_id===origin.step.row_id && s.token===origin.step.step_token),mismatch);
    return {group,step,source:origin.copy?step:undefined,matches:[step],action:origin.action,position:origin.position};
  }
  if (origin.kind==='method') {
    const related=groups.flatMap(group=>group.steps.filter(s=>s.method_index===origin.index).map(step=>({group,step})));
    if (!related.length || related.some(({step})=>clean(step.test)!==clean(origin.row[0]))) throw new Error(mismatch);
    const repeated=groups.some(group=>group.steps.some(step=>step.method_index!==origin.index &&
      clean(step.test)===clean(origin.row[0])));
    if (repeated && related.some(({step})=>clean(step.method)!==clean(origin.row[1]) ||
        clean(step.condition)!==clean(origin.row[2]))) throw new Error(mismatch);
    const local=related.find(item=>item.group.id===origin.currentGroup);
    return {...(local ?? related[0]),related,action:'edit',matches:[],
      unscoped:!local && related.some(item=>item.group.id!==related[0].group.id)};
  }
  const group=one(groups.filter(g=>groupLabel(g.label)===groupLabel(origin.label) ||
    groups.length===1 && /^test sequence$/i.test(origin.label)),mismatch);
  const options=groups.flatMap(g=>g.steps.filter(s=>s.sequence_row_index===origin.index));
  if (!options.length || options.some(s=>clean(s.test)!==clean(origin.test))) throw new Error(mismatch);
  const test=options[0].test;
  const matches=group.steps.filter(s=>s.test===test);
  const expected=matches.map(s=>s.token.replace(/\s/g,'')).join(',');
  if (origin.original.replace(/\s/g,'').replaceAll('，',',')!==expected) throw new Error(mismatch);
  const inferred=origin.typed!==undefined?inferSequenceChange(group,test,origin.typed):undefined;
  const step=inferred?.step_ids?one(matches.filter(s=>inferred.step_ids!.includes(s.step_id)),mismatch):matches[0];
  const choices=fieldVariants(matches.length?matches:options);
  return {group,step,matches,action:inferred?.action ?? 'insert',position:inferred?.position,
    source:choices.length===1?choices[0]:undefined,hint:origin.typed!==undefined && !inferred?
      'These numbers do not identify one change. Choose a step and action, or cancel to keep editing.':undefined};
}

export function stepFields(item:StepFields):StepFields;
export function stepFields(item:StepFields,base:StepFields):Partial<StepFields>;
export function stepFields(item:StepFields,base?:StepFields) {
  const fields:Partial<StepFields>={};
  for(const key of Object.keys(emptyFields) as (keyof StepFields)[]) {
    if (!base || item[key]!==base[key]) fields[key]=item[key] ?? '';
  }
  return fields;
}

export function relatedSteps(groups:PlanGroup[],item:Pick<StepFields,'test'|'method'|'condition'>) {
  return groups.flatMap(group=>group.steps.filter(step=>step.test===item.test &&
    step.method===item.method && step.condition===item.condition).map(step=>({group,step})));
}

// Initial/final wording belongs to its original occurrence. Leave description
// generation to Matrix unless the operator enters text or explicitly duplicates.
export const methodFields=(source:StepFields)=>({...stepFields(source),description:''});
export function insertCommand(group:PlanGroup,position:number,fields:StepFields):StepChange {
  const {test,method,condition,requirement,description}=fields;
  return {action:'insert',group_id:group.id,position,test,method,condition,requirement,...(description && {description})};
}

export function fieldVariants(steps:PlanStep[]) {
  const seen=new Map<string,PlanStep>();
  for(const step of steps) {
    const key=JSON.stringify([step.test,step.method,step.condition,step.requirement]);
    const prior=seen.get(key);
    if (!prior) seen.set(key,step);
    else if (prior.description!==step.description) {
      // Initial/final wording belongs to its occurrence, not a new insert.
      seen.set(key,{...prior,description:''});
    }
  }
  return [...seen.values()];
}

function sameTestNumbers(steps:string[],test:string) {
  return steps.flatMap((name,i)=>name===test?[i+1]:[]).join(', ');
}

export function renumbered(group:PlanGroup,action:StepChange['action'],position:number,from:number|undefined,test:string) {
  const steps=group.steps.map(s=>s.test);
  const before=sameTestNumbers(steps,test);
  if (from && action!=='insert') steps.splice(from-1,1);
  if (action!=='remove') steps.splice(position-1,0,test);
  return [before,sameTestNumbers(steps,test)];
}

// Compare the whole resulting sequence. A typed number alone is never a step ID.
export function inferSequenceChange(group:PlanGroup,test:string,text:string):StepChange|undefined {
  const value=text.trim();
  if (value && !/^[1-9]\d*(?:\s*[,，]\s*[1-9]\d*)*$/.test(value)) return;
  if (group.steps.some((step,i)=>step.sequence!==i+1 || stepNumber(step)!==String(i+1))) return;
  const numbers=value?value.split(/[,，]/).map(Number):[];
  if (numbers.some((n,i)=>n>group.steps.length+1 || i>0 && numbers[i-1]>=n)) return;
  const after=numbers.join(', ');
  const current=group.steps.filter(s=>s.test===test);
  const matches:StepChange[]=[];
  if (numbers.length===current.length+1) {
    const [source,...other]=fieldVariants(current);
    if (other.length) return;
    for (const position of numbers) {
      if (renumbered(group,'insert',position,undefined,test)[1]===after) {
        matches.push(insertCommand(group,position,source?methodFields(source):{...emptyFields,test}));
      }
    }
  } else if (numbers.length===current.length-1) {
    for (const step of current) {
      if (renumbered(group,'remove',0,step.sequence,test)[1]===after)
        matches.push({action:'remove',step_ids:[step.step_id]});
    }
  } else if (numbers.length===current.length && current.map(s=>s.sequence).join(', ')!==after) {
    for(const step of current) for(const position of numbers) {
      if (position<=group.steps.length && position!==step.sequence &&
          renumbered(group,'move',position,step.sequence,test)[1]===after)
        matches.push({action:'move',position,step_ids:[step.step_id]});
    }
  }
  return matches.length===1?matches[0]:undefined;
}
