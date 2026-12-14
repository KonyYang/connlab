import { useState } from 'react';
import type { ReportConsistency } from '../../api/reportAuthoringDelivery';
import './reportConsistency.css';

export type ChapterLinks = ReadonlyMap<number,() => void>;

export function ConsistencyReview({review,chapterLinks,disabled,onSubmit,onEditing}: {
  review:ReportConsistency; chapterLinks?:ChapterLinks; disabled:boolean;
  onSubmit:(decisions:{id:string;reason:string}[]) => void; onEditing:(editing:boolean) => void;
}) {
  const eligible = review.items.filter(item => !item.blocking);
  const checkBasis = eligible.some(item => item.id === 'specification-basis');
  const checkWording = eligible.some(item => item.id !== 'specification-basis');
  const initial = Object.fromEntries(eligible.map(item => [item.id,item.reason || '']));
  const [reasons,setReasons] = useState<Record<string,string>>(initial);
  const [confirmed,setConfirmed] = useState(false);
  const decisions = eligible.map(({id}) => ({id,reason:reasons[id].trim()}));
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
            <small>{item.id === 'specification-basis' ? 'Reference information' : 'Expected'}</small>{item.proposed || '—'}
          </div>}
        </div>
        {item.blocking ? <p className="report-workspace-blocker">Correction required. {item.reason}</p> :
          <label>{item.id === 'specification-basis' ? 'Applicable specification, source and reason' : 'Reason for keeping ' + item.label}
            <textarea disabled={disabled} rows={2} value={reasons[item.id]}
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
        {checkWording && 'I confirm the retained wording is equivalent to the current requirements.'}
      </label>
      <div className="report-workspace-action-row">
        <button type="button" className="ui-secondary-action"
          disabled={disabled || !confirmed || !changed(reasons) || decisions.some(item => !item.reason)}
          onClick={() => onSubmit(decisions)}>Record consistency review</button>
        {changed(reasons) && <button type="button" disabled={disabled} onClick={() => update(initial)}>Discard reason edits</button>}
      </div>
    </>}
  </section>;
}
