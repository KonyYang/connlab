import {useId,useMemo} from 'react';
import type {PlanGroup,PlanStep,StepChange,StepFields} from '../../api/reportStepPlan';
import {emptyFields,fieldVariants,groupName,methodFields,relatedSteps,renumbered,stepNumber,stepFields,stepName,type PlanItem} from './reportStepPlan';

type Scope='step'|'group'|'pick'|'all';
export type PlanScope={scope:Scope;ids:string[]};

export function PlanRange({anchor,related,range,unscoped,change,oneStep}:{
  anchor:PlanItem;related:PlanItem[];range:PlanScope;unscoped?:boolean;oneStep:boolean;change:(next:PlanScope)=>void;
}) {
  const name=useId();
  const {scope,ids}=range;
  const local=related.filter(item=>item.group.id===anchor.group.id);
  if (related.length<=1) return null;
  function choice(key:Scope,title:string,items:PlanItem[]) {
    return <label className="rs-option"><input type="radio" name={name} checked={key===scope}
      onChange={()=>change({scope:key,ids:items.map(item=>item.step.step_id)})}/>{title}</label>;
  }
  return <fieldset className="rs-range">
    <legend>Apply technical changes to</legend>
    {oneStep && choice('step','This step',[anchor])}
    {!unscoped && (!oneStep || local.length>1) && choice('group',groupName(anchor.group)+' only',local)}
    {choice('pick','Selected steps',[])}
    {choice('all','All '+related.length+' related steps',related)}
    {scope==='pick' && <div className="rs-select-steps">{related.map(item=>{
      const id=item.step.step_id;
      const checked=ids.includes(id);
      return <label key={id} className="rs-option"><input type="checkbox" checked={checked}
        onChange={()=>change({scope,ids:checked?ids.filter(x=>x!==id):[...ids,id]})}/>
        {stepName(item)}{item.step.requirement!==anchor.step.requirement && ' · '+(item.step.requirement || 'No requirement')}</label>;
    })}</div>}
    {scope==='all' && <small>{[...new Set(related.map(item=>groupName(item.group)))].join(', ')}</small>}
  </fieldset>;
}

export function PlanFields({groups,group,insert,fields,change}:{
  groups:PlanGroup[];group:PlanGroup;insert:boolean;fields:StepFields;change:(value:StepFields)=>void;
}) {
  const list=useId();
  const tests=useMemo(()=>fieldVariants(groups.flatMap(g=>g.steps)).map(step=>({...step,description:''})),[groups]);
  const choices=tests.filter(step=>step.test===fields.test);
  const selected=choices.find(step=>!Object.keys(stepFields(step,fields)).length);
  function name(test:string) {
    const local=fieldVariants(group.steps.filter(step=>step.test===test));
    const candidates=local.length?local:tests.filter(step=>step.test===test);
    const empty=Object.keys(stepFields({...fields,test:''},emptyFields)).length===0;
    if (insert && (empty || selected)) {
      change(candidates.length===1?methodFields(candidates[0]):{...emptyFields,test});
    } else change({...fields,test});
  }
  function value(key:Exclude<keyof StepFields,'test'>,label:string) {
    return <label>{label}<textarea rows={1} value={fields[key]} onChange={event=>change({...fields,[key]:event.target.value})}/></label>;
  }
  return <div className="rs-fields">
    <label>Test<input type="text" list={insert?list:undefined} required value={fields.test}
      placeholder="Choose a test or type a name" onChange={event=>name(event.target.value)}/></label>
    {insert && <datalist id={list}>{[...new Set(tests.map(t=>t.test))].map(test=><option key={test} value={test}/>)}</datalist>}
    {insert && choices.length>1 && <label>Use existing method<select value={selected?.step_id ?? ''}
      onChange={event=>{
        const option=choices.find(step=>step.step_id===event.target.value);
        if (option) change({...methodFields(option),description:fields.description});
      }}><option value="">Select a method or enter the fields</option>
      {choices.map(step=><option key={step.step_id} value={step.step_id}>
        {[step.method,step.condition,step.requirement,step.description].filter(Boolean).join(' · ') || step.test}
      </option>)}</select></label>}
    {value('method','Method')}{value('condition','Condition')}
    {value('requirement','Requirement')}{value('description','Step Description')}
  </div>;
}

function range(from:number,through:number) {
  return from===through?String(from):from+'–'+through;
}
export function PlanImpact({group,groups,step,action,fields,position,selected}:{
  group:PlanGroup;groups:PlanGroup[];step?:PlanStep;action:StepChange['action'];fields:StepFields;position:number;selected:number;
}) {
  if (action==='edit') return <small>Matrix and Chapters 4–6 · {selected?selected+' selected':'Choose at least one step'}.
    {selected>1 && ' Only changed fields will be shared.'}</small>;
  const total=group.steps.length;
  const test=action==='insert'?fields.test:step?.test;
  const [before,after]=test?renumbered(group,action,position,step?.sequence,test):[];
  const start=action==='insert'?position:(step?.sequence ?? 0)+1;
  const shift=action==='insert'?1:-1;
  const reuse=action==='insert' && relatedSteps(groups,fields).length>0;
  return <div className="rs-impact">
    <strong>{groupName(group)} · {action==='insert'?'New Step '+position:action==='move'?
      'Step '+(step?stepNumber(step):'')+' → '+position:'Remove Step '+(step?stepNumber(step):'')}</strong>
    {action!=='move' && start<=total && <span> · Steps {range(start,total)} → {range(start+shift,total+shift)}</span>}
    <div>Matrix · Ch. 4{test?' '+test+' '+(before || '—')+' → '+(after || '—'):''} · Ch. 5 {reuse?'reuse method':'update methods'} · Ch. 6 update results</div>
    {action==='remove' && <div>Recorded results and linked data are protected.</div>}
  </div>;
}
