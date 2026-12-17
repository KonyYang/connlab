import type { ReportChapter, ResultIssue } from '../../api/reportChapters';
import { ActionButton } from '../../components/common/Actions';
import { UiIcon } from '../../components/common/UiIcon';
import './chapterFacts.css';

export function ChapterFacts({chapter}: {chapter:ReportChapter}) {
  const notes = [...new Set(chapter.fact_notes)].filter(note=>note && note !== chapter.wording?.reason);
  const sources = [...new Set(chapter.fact_sources)].filter(Boolean);
  if (!notes.length && !sources.length && !chapter.conclusion_conflict) return null;
  return <div className="chapter-facts">
    {chapter.conclusion_conflict && <div className="chapter-fact-note" role="alert">
      <UiIcon name="warning"/><strong>Saved conclusion</strong><span>{chapter.conclusion_conflict}</span>
    </div>}
    {notes.map(note=><div key={note} className="chapter-fact-note" role="status">
      <UiIcon name="warning"/><span>{note}</span>
    </div>)}
    {!!sources.length && <details><summary>Project sources</summary>
      {sources.map(source=><p key={source}>{source}</p>)}
    </details>}
  </div>;
}

type IssueProps = {
  issues:ResultIssue[]; disabled:boolean; locate?:(issue:ResultIssue)=>void;
};
export function ConclusionIssues({issues,disabled,locate}:IssueProps) {
  function issueRow(issue:ResultIssue, index:number) {
    const {group_id,group_label,row_id,step_token,test_item,reason} = issue;
    const group = group_label?.replace(/^group\s+/i,'') || group_id;
    const label = [group && 'Group '+group, step_token && 'Step '+step_token, test_item].filter(Boolean).join(' · ');
    return <div className="chapter-result-issue" key={index}>
      <span>{reason}</span>
      {locate && group_id && row_id && step_token ?
        <ActionButton size="compact" variant="quiet" icon="arrow-right" disabled={disabled}
          onClick={()=>locate(issue)}>{label}</ActionButton> : label && <strong>{label}</strong>}
    </div>;
  }
  return <section className="chapter-result-check wording-warning" aria-label="Results to check">
    <div className="chapter-fact-note"><UiIcon name="warning"/>Check results before release</div>
    {issueRow(issues[0],0)}
    {issues.length > 1 && <details>
      <summary>{issues.length-1} more to check</summary>
      {issues.slice(1).map(issueRow)}
    </details>}
  </section>;
}
