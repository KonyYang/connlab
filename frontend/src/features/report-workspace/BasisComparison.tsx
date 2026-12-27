import {Fragment, type ReactNode} from 'react';
import type {StepBasis} from '../../api/worksheetBasis';
import type {WorksheetMeasurement} from '../../api/resultsWorksheet';
import {ActionButton} from '../../components/common/Actions';

type Value=string|null|undefined;
type Text={result:string;comment:string};
type Scope=keyof StepBasis['matrix'];
type Row=[string,Value,Value,Value];
const labels:Record<Scope,string>={
  samples:'Samples',sample_note:'Sample allocation',test:'Test',method:'Method',condition:'Condition',
  requirement:'Requirement',description:'Step Description',phase:'Stage',
};

function Facts({heading,fields}:{heading:string[];fields:Row[]}) {
  return <table>
    <thead><tr>{heading.map(title=><th key={title} scope="col">{title}</th>)}</tr></thead>
    <tbody>{fields.map(([label,old,value,reference])=>
      <tr key={label}>
        <th scope="row">{label}</th>
        <td data-label={heading[1]}>{read(old)}</td>
        <td data-label={heading[2]}>{read(value)}{change(old,value,'Changed',label)}</td>
        <td data-label={heading[3]}>{read(reference)}{change(value,reference,'Differs',label)}</td>
      </tr>)}</tbody>
  </table>;
}

const read=(value:Value)=>value==null?<i>Unavailable</i>:value===''?<i>(blank)</i>:<bdi>{value}</bdi>;
function change(before:Value,after:Value,label:string,field:string) {
  // Word line separators and Matrix newlines differ. Compare authored cells literally.
  const normalized=(value:string)=>field==='Result' || field==='Comment'?value:value.trim().replace(/\s+/gu,' ');
  return before!=null && after!=null && normalized(before)!==normalized(after) ? <strong className="c6-diff">{label}</strong> : null;
}
// Expose only explicitly named stages. Never infer equivalence, convert units
// or assign an unlabeled threshold to another measurement.
function Stages({data}:{data:StepBasis}) {
  if(!data.metrics?.includes('llcr')) return null;
  const rows=[
    ['Chapter 5',data.word?.method_requirement],
    ['Chapter 6',data.word?.requirement],
    ['Matrix',data.matrix.requirement],
  ].flatMap(([source,text])=>(text ?? '').split(/[;；\n\u2028]/u).flatMap(raw=>{
    const stage=/^\s*(Initial|ΔR)\s*(?=[<>=≤≥:])/iu.exec(raw)?.[1];
    return stage?[{source,stage,raw}]:[];
  }));
  if(!rows.length) return null;
  return <table aria-label="LLCR by stage"><thead><tr>
    <th scope="col">Source</th><th scope="col">Stage</th><th scope="col">Requirement</th>
  </tr></thead><tbody>{rows.map(({source,stage,raw},index)=><tr key={index}>
    <th scope="row">{source}</th><td data-label="Stage">{stage}</td>
    <td data-label="Requirement">{raw}</td>
  </tr>)}</tbody></table>;
}
const states={request:'Retest required',cancel:'Retest cancelled',complete:'Retest completed'};
function History({data,measurement}:{data:StepBasis;measurement?:WorksheetMeasurement}) {
  const {history,continued,rounds,measurements}=data;
  return <>
    {history && <p>Last recorded confirmation · v{history.version} · {history.decision.outcome} ·
      {' '}{history.decision.confirmed_by} · {history.decision.confirmed_at} · Matrix {history.matrix_id}
      <br/>{continued?'The same observation and report receipt can be traced across unchanged revisions. No new signature.':
        'History only. Check the current decision in the worksheet.'}</p>}
    {rounds.length>0 && <section>
      <h3>Retest history · Recorded sequence</h3>
      {rounds.map(round=><p key={round.id}>#{round.sequence} · {states[round.state]} · {round.id}<br/>
        Occurred {round.occurred_at} · Recorded {round.recorded_at}</p>)}
    </section>}
    {(data.metrics?.length || measurement || measurements.length>0) ? <section>
      <h3>Measurements · {[...new Set([...(data.metrics ?? []),...measurements.map(item=>item.metric)])].filter(Boolean).map(item=>item?.toUpperCase()).join(' / ')}</h3>
      {measurement && <p>{measurement.source_name} · {measurement.summary}<br/>
        {measurement.baseline && <>Initial reference · Step {measurement.baseline.step_token} ·
          {' '}v{measurement.baseline.draft_version}<br/></>}
        {measurement.status!=='confirmed' || measurement.basis!==data.basis?'Review data before confirming.':
          'Check the current source and stage in Review data.'}</p>}
      {measurements.map((item,index)=><details key={index}>
        <summary>Recorded evidence · {item.confirmed_at} · {item.summary}</summary>
        {item.result_id && <p>Result ID · {item.result_id}</p>}
        {!!item.sample_ids?.length && <p>Samples · {item.sample_ids.join(', ')}</p>}
        Source · {read(item.source_sha256 ?? item.source_fingerprint)}
        {item.baseline_id && <p>Initial reference · {item.baseline_id} · {read(item.baseline_source_sha256)}</p>}
      </details>)}
    </section>:null}
  </>;
}

export function BasisComparison({data,input,measurement}:{data:StepBasis;input:Text;measurement?:WorksheetMeasurement}) {
  const {word,matrix,prior,previous,history}=data, old=prior?.values;
  const chapter5=word?.method_row && word.method_table
    ? 'Chapter 5 · Table '+word.method_table+' · Row '+word.method_row : 'Chapter 5';
  const sections:[string,ReactNode][]=[
    ['Chapter 4',<Facts heading={['Field','Previous report','Current report','Matrix']} fields={[
      ['Samples',old?.samples,word?.samples,matrix.samples],
    ]}/>],
    [chapter5,<><Facts heading={['Field','Previous report','Current report','Matrix']} fields={[
      ['Method',old?.method,word?.method,matrix.method],
      ['Condition',old?.condition,word?.condition,matrix.condition],
      ['Requirement',old?.method_requirement,word?.method_requirement,matrix.requirement],
    ]}/><Stages data={data}/></>],
    ['Chapter 6 · Step '+data.step_token,<>
      <Facts heading={['Field','Previous report','Current report','Matrix']} fields={[
        ['Test',old?.test,word?.test,matrix.test],
        ['Step Description',old?.description,word?.description,matrix.description],
        ['Requirement',old?.requirement,word?.requirement,matrix.requirement],
      ]}/>
      <Facts heading={['Field','Previous report','Current report','Worksheet']} fields={[
        ['Result',old?.result,word?.result,input.result],['Comment',old?.comment,word?.comment,input.comment],
      ]}/>
      {history && <Facts heading={['Field','Last signed','Worksheet','Current report']} fields={[
        ['Result',history.result,input.result,word?.result],['Comment',history.comment,input.comment,word?.comment],
      ]}/>}
    </>],
    ['Matrix · v'+data.revision,<>
      <p>Group {data.group_id} · Row {data.row_id} · Matrix {data.matrix_id}</p>
      <Facts heading={['Field',previous?'Matrix v'+previous.revision:'Previous Matrix','Current Matrix','Last signed']}
        fields={(Object.keys(labels) as Scope[]).map(key=>[
          labels[key],previous?.scope[key],matrix[key],history?.scope?.[key],
        ])}/>
      {!previous && <p>No earlier Matrix row with a verified identity.</p>}
    </>],
    ['Evidence',<History data={data} measurement={measurement}/>],
  ];
  return <>
    <p>{/^group\b/i.test(data.group_label)?data.group_label:'Group '+data.group_label} · Step {data.step_token} · {data.matrix.test} · {data.file_name || 'No current report'}</p>
    {data.issue && <p role="alert" className="c6-basis-warning">{data.issue}</p>}
    {data.rounds.length>0 && <p>{states[data.rounds.at(-1)!.state]} · {data.rounds.at(-1)!.id}</p>}
    <nav aria-label="Go to source">{sections.map(([name],index)=>
      <ActionButton key={name} size="compact" variant="quiet" onClick={e=>{
        const heading=e.currentTarget.closest('dialog')?.querySelectorAll('h2')[index];
        heading?.focus({preventScroll:true});
        const body=heading?.closest('.c6-basis-body');
        if (body && heading) body.scrollTop+=heading.getBoundingClientRect().top-body.getBoundingClientRect().top-8;
      }}>{name}</ActionButton>)}</nav>
    <details>
      <summary>Report versions · {data.status} · {data.basis.slice(0,12) || 'Unavailable'}</summary>
      <p>Current · {read(data.basis || null)}<br/>Previous · {read(prior?.sha256)}</p>
    </details>
    <p>{prior?.issue || old?.issue || (!prior && 'Previous report file unavailable.')}</p>
    {data.metrics?.includes('llcr') && <p>LLCR · Verify Initial and ΔR separately for this measurement stage.
      A combined Chapter 5 requirement does not confirm a stage limit.</p>}
    {sections.map(([name,body])=><Fragment key={name}>
      <h2 tabIndex={-1}>{name}</h2>{body}
    </Fragment>)}
    {!history && !data.measurements.length && !data.rounds.length && !measurement && <p>No recorded evidence for this step.</p>}
  </>;
}
