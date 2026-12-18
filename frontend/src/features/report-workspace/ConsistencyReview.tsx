import { useState } from 'react';
import type { ReportConsistency } from '../../api/reportAuthoringDelivery';
import './reportConsistency.css';

export type ChapterLinks = ReadonlyMap<number,() => void>;

const modelDifference = (id:string) => id.startsWith('product-model-');
function modelFields(value:string) {
  const separator=value.indexOf('|');
  // Remove only the delimiter padding. Preserve spaces entered while typing.
  return separator<0 ? [value,''] : [value.slice(0,separator).replace(/ $/,''),value.slice(separator+1).replace(/^ /,'')];
}

function ModelReason({value,update}:{value:string;update:(reason:string)=>void}) {
  const [source,reason]=modelFields(value);
  return <div className="consistency-values">
    <label>Supporting source
      <input placeholder="Document and location" value={source}
        onChange={e=>update(e.target.value.replaceAll('|','')+' | '+reason)}/>
    </label>
    <label>Reason for the model difference
      <input value={reason} onChange={e=>update(source+' | '+e.target.value)}/>
    </label>
  </div>;
}

export function ConsistencyReview({review,chapterLinks,disabled,onSubmit,onEditing}: {
  review:ReportConsistency; chapterLinks?:ChapterLinks; disabled:boolean;
  onSubmit:(decisions:{id:string;reason:string}[]) => void; onEditing:(editing:boolean) => void;
}) {
  const eligible = review.items.filter(item => !item.blocking);
  const checkBasis = eligible.some(item => item.id === 'specification-basis');
  const checkModels = eligible.some(item=>modelDifference(item.id));
  const checkUsage = eligible.some(item => item.usage_window);
  const checkWording = eligible.some(item => !item.usage_window && item.id !== 'specification-basis' && !modelDifference(item.id));
  const initial = Object.fromEntries(eligible.map(item => [item.id,item.reason || '']));
  const [reasons,setReasons] = useState<Record<string,string>>(initial);
  const [confirmed,setConfirmed] = useState(false);
  const decisions = eligible.map(({id}) => ({id,reason:reasons[id].trim()}));
  const incomplete = decisions.some(({id,reason}) => !reason ||
    (modelDifference(id) && modelFields(reason).some(field=>!field.trim())));
  const changed = (values:Record<string,string>) => eligible.some(item => values[item.id] !== initial[item.id]);
  function update(values:Record<string,string>) {
    setReasons(values);
    setConfirmed(false);
    onEditing(changed(values));
  }
  const chapters = [...new Set(review.items.map(item => item.chapter))];
  return <section className="consistency-review" aria-label="Chapter consistency">
    <h4>Chapter consistency</h4>
    {review.notices?.map((notice,i) => <p key={i}>{notice}</p>)}
    {!review.items.length && <p>No differences found in the checked content.</p>}
    {chapters.map(chapter => <section key={chapter ?? 'other'}>
      <header><strong>{chapter === null ? 'Report' : 'Chapter ' + chapter}</strong>
        {chapter !== null && chapterLinks?.has(chapter) &&
          <button type="button" className="report-editor-link" disabled={disabled} onClick={() => {
            if (!changed(reasons) || window.confirm('Leave this review and discard unrecorded reasons?')) chapterLinks.get(chapter)?.();
          }}>Open Chapter {chapter}</button>}
      </header>
      {review.items.filter(item => item.chapter === chapter).map(item => <div className="consistency-item" key={item.id}>
        <strong>{item.label}</strong>
        <div className="consistency-values">
          <div><small>In Word</small>{item.current || '—'}</div>
          {(item.proposed || !item.id.startsWith('unfilled-')) && <div>
            <small>{modelDifference(item.id) ? 'Elsewhere in Word' :
              item.id === 'specification-basis' ? 'Reference information' : 'Expected'}</small>{item.proposed || '—'}
          </div>}
        </div>
        {item.blocking ? <p className="report-workspace-blocker">Correction required. {item.reason}</p> :
          modelDifference(item.id) ? <fieldset className="model-review" disabled={disabled}>
            <legend>Correct the model in Word or document a verified difference</legend>
            <ModelReason value={reasons[item.id]} update={value=>update({...reasons,[item.id]:value})}/>
            {item.reason && reasons[item.id]===item.reason && <small>Recorded for this comparison</small>}
          </fieldset> :
          <label>{item.usage_window ? 'Actual dates used | certificate or log reference' :
            item.id === 'specification-basis' ? 'Applicable specification, source and reason' : 'Reason for keeping ' + item.label}
            <textarea disabled={disabled} rows={2} value={reasons[item.id]}
              placeholder={item.usage_window ? 'YYYY-MM-DD to YYYY-MM-DD | source' : undefined}
              onChange={event => update({...reasons,[item.id]:event.target.value})} />
            {item.reason && reasons[item.id] === item.reason && <small>Recorded for this comparison</small>}
          </label>}
      </div>)}
    </section>)}
    {!!eligible.length && <>
      {checkWording && <p>Keep wording only when the meaning is unchanged. If the test or requirement changed, correct the Matrix first.</p>}
      <label className="report-batch-check"><input type="checkbox" disabled={disabled} checked={confirmed}
        onChange={event => setConfirmed(event.target.checked)} />
        {checkBasis && 'I checked the original documents and verified the applicable specification. '}
        {checkUsage && 'I verified the dates of use and calibration evidence. '}
        {checkModels && 'I verified the model differences against the cited sources. '}
        {checkWording && 'I confirm the retained wording is equivalent to the current requirements.'}
      </label>
      <div className="report-workspace-action-row">
        <button type="button" className="ui-secondary-action"
          disabled={disabled || !confirmed || !changed(reasons) || incomplete}
          onClick={() => onSubmit(decisions)}>Record consistency review</button>
        {changed(reasons) && <button type="button" disabled={disabled} onClick={() => update(initial)}>Discard reason edits</button>}
      </div>
    </>}
  </section>;
}
