import { useState } from 'react';
import type { WordingTemplate } from '../../api/reportWording';
import { scenarioLabels } from '../../api/reportWording';
import { ActionBar, ActionButton, IconButton, SearchField } from '../../components/common/Actions';
import { WordingDifference, WordingPreview } from './WordingPreview';
import { planFor, type WordingProps } from './wordingPlan';

function choices(templates:WordingTemplate[], recommended?:string) {
  const recent = templates.filter(t=>t.id !== recommended && t.last_used)
    .sort((a,b)=>b.last_used!.localeCompare(a.last_used!)).slice(0,5);
  const remaining = templates.filter(t=>t.id !== recommended && !recent.includes(t));
  return [
    {label:'Recommended',items:templates.filter(t=>t.id === recommended)},
    {label:'Recently used',items:recent},
    {label:'More templates',items:remaining.filter(t=>t.rendered)},
    {label:'Check requirements',items:remaining.filter(t=>!t.rendered)},
  ].filter(group=>group.items.length);
}

export function UseWording(props:WordingProps) {
  const {context,current,apply,close,manage,disabled,protectedBody} = props;
  const [id,setId] = useState(props.selected || context.selected_id);
  const [query,setQuery] = useState('');
  const [confirm,setConfirm] = useState<{id:string;current:string}>();
  const groups = choices(context.templates.filter(t=>
    [t.name,t.text,t.rendered,scenarioLabels[t.scenario]].some(value=>value?.toLowerCase().includes(query.trim().toLowerCase()))
  ),context.selected_id);
  const templates = groups.flatMap(group=>group.items);
  const selected = templates.find(t=>t.id === id) ?? templates[0];
  const proposed = selected?.rendered;
  const plan = selected && planFor(selected,props);
  const reviewing = selected && confirm?.id === selected.id && confirm.current === current;
  const replace = () => setConfirm({id:selected.id,current});
  return <div className="wording-panel" role="region" aria-label="Choose a template">
    <div className="wording-row">
      <SearchField label="Search templates" placeholder="Search templates" value={query}
        onChange={e=>{setQuery(e.target.value); setConfirm(undefined);}}/>
      <ActionButton icon="library" variant="quiet" onClick={manage}>Manage templates</ActionButton>
      <IconButton icon="close" label="Close template selection" variant="quiet" onClick={close}/>
    </div>
    {!selected ? <p>No matching templates.</p> : <div className="wording-choices">
      <div className="wording-list">
        {groups.map(group=><div key={group.label}>
          <b>{group.label}</b>
          {group.items.map(item=><button type="button" key={item.id} className="wording-option"
            aria-pressed={item.id === selected.id} onClick={()=>{setId(item.id); setConfirm(undefined);}}>
            {item.name}{item.preferred ? ' · Preferred' : ''}
          </button>)}
        </div>)}
      </div>
      <div className="wording-selection">
        <strong>Preview for this project</strong>
        <WordingPreview text={selected.text} values={context.values} rendered={selected.rendered}/>
        {'blocked' in plan ? (selected.chapter === 1 && plan.blocked === context.reason ? null :
          <p role="status">{plan.blocked}</p>) : <>
          {reviewing ? <>
            <WordingDifference before={current} after={proposed!}/>
            <p>This replaces the entire chapter, including your manual changes.</p>
          </> : plan.help && <p>{plan.help}</p>}
          <ActionBar className="wording-end" label="Apply template">
            {reviewing && <ActionButton onClick={()=>setConfirm(undefined)}>Cancel</ActionButton>}
            {!reviewing && plan.insert && !protectedBody &&
              <ActionButton variant="quiet" onClick={replace}>Replace all instead…</ActionButton>}
            {!reviewing && plan.insertion && <ActionButton icon="plus" disabled={disabled}
              onClick={()=>apply(plan.insertion!.value,selected.id,'Inserted before your existing text.',plan.insertion!.prefix)}>
              Insert before my text</ActionButton>}
            <ActionButton icon={plan.insert && !reviewing ? 'plus' : 'copy'} variant="primary" disabled={disabled}
              onClick={()=>{
                if (reviewing) apply(proposed!,selected.id,'Chapter wording replaced.');
                else if (plan.review) replace();
                else apply(plan.value,selected.id,plan.message,plan.prefix);
              }}>{reviewing ? 'Replace entire chapter' : plan.label}</ActionButton>
          </ActionBar>
        </>}
      </div>
    </div>}
  </div>;
}
