import {useInternalReport} from './reportContentMode';
import {IconButton} from '../../components/common/Actions';
import {useTestedGroups} from './TestedProgress';
import {UiIcon} from '../../components/common/UiIcon';
import type {WorksheetGroup} from '../../api/resultsWorksheet';
import type {worksheetProgress} from './worksheetProgress';

type Progress=ReturnType<typeof worksheetProgress>;
type Navigation={
  group:WorksheetGroup; groups:WorksheetGroup[]; progress:Progress; locked:boolean;
  go:(group:WorksheetGroup,index?:number)=>void;
};
export function GroupNavigation({group,groups,progress,locked,go}:Navigation) {
  const internal=useInternalReport();
  const testedGroups=useTestedGroups();
  const current=groups.indexOf(group);
  const previous=groups.slice(0,current).reverse().find(g=>g.rows.length);
  const next=groups.slice(current+1).find(g=>g.rows.length);
  const more=groups.length>1;
  const label=/^group\s/i.test(group.label)?group.label:'Group '+group.label;
  const samples=group.rows[0]?.samples?.trim();
  const shared=samples && group.rows.every(row=>row.samples?.trim()===samples);
  const numeric=samples && /^\d+$/.test(samples);
  const quantity=numeric && internal ? samples+(samples==='1'?' sample':' samples') :
    numeric && more ? samples+(samples==='1'?' set':' sets') : samples;
  return <>
    {more?<div className="c6-switch">
      <IconButton label="Previous group" icon="arrow-left" disabled={locked || !previous}
        onClick={()=>previous && go(previous)}/>
      <div className="c6-group-picker">
        <select className="cl-select" aria-label="Current group" value={group.id} disabled={locked}
          onChange={e=>{const to=groups.find(g=>g.id===e.currentTarget.value);if(to)go(to);}}>
          {groups.map(g=>{
            const summary=testedGroups?.get(g.id);
            return <option key={g.id} value={g.id} disabled={!g.rows.length}>
              {g.label}{summary && (summary.total?' · '+summary.tested+'/'+summary.total+' done':' · Not applicable')}
              {summary?.na?' · '+summary.na+' N/A':''}
              {summary?.incomplete?' · '+summary.incomplete+' incomplete':''}
              {summary?.conflicts.length?' · Check execution':''}
              {summary?.managed && ' · '+summary.managed}
              {summary?.retests.some(({step})=>step.retest_id) && ' · Retest required'}
              {summary?.retests.some(({step})=>step.retest_review) && ' · Review after retest'}
              {summary?.legacy && progress.groups.get(g.id)?.hasFailure?' · Fail':''}
              {summary && Object.values(summary.issues).filter(Boolean).map(text=>' · '+text).join('')}
            </option>;
          })}
        </select>
        <span aria-hidden="true">{label}<UiIcon name="chevron-down"/></span>
      </div>
      <IconButton label="Next group" icon="arrow-right" disabled={locked || !next}
        onClick={()=>next && go(next)}/>
    </div>:<h3>{label}</h3>}
    {shared && <span title="Matrix samples">{(internal ? !numeric : !more) && 'Samples '}{quantity}</span>}
  </>;
}
