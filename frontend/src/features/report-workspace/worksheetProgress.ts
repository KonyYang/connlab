import type {
  WorksheetDrafts, WorksheetMeasurement, WorksheetPlan, WorksheetWord,
} from '../../api/resultsWorksheet';
import {compareGroup} from './worksheetComparison';
import {groupTargets, type ConfirmTarget} from './worksheetConfirmations';
import {rowKey, type Entry} from './worksheetEdits';
import {resultState} from './worksheetState';

type Comparison=ReturnType<typeof compareGroup>;
export type Counts={total:number; signed:number; written:number; specialist:number; pending:number};
type GroupProgress={comparison:Comparison; targets:ConfirmTarget[]|undefined; counts:Counts; hasFailure:boolean};

// Word rows do not change on keystrokes. Keep this index local to one plan/Word
// snapshot, so an edit can invalidate a measurement without rematching a table.
export function worksheetComparisons(plan:WorksheetPlan,word?:WorksheetWord) {
  const byGroup=new Map<string,Comparison>();
  const bodies=new Map<string,NonNullable<WorksheetWord['body_receipts']>[number]>();
  if (word?.status==='current' && word.project_id===plan.project_id && word.matrix_id===plan.matrix_id && word.basis) {
    for (const receipt of word.body_receipts ?? []) bodies.set(rowKey(receipt),receipt);
  }
  const matches=new Map<string,Comparison['rows'][number]>();
  for (const group of plan.groups) {
    // An empty template may predate the latest Matrix reorder. Drafts are keyed by the current plan.
    const comparison=compareGroup(plan,group,word?.generated_layout?undefined:word);
    byGroup.set(group.id,comparison);
    const tokens=new Set<string>();
    const repeated=new Set<string>();
    for (const {step} of comparison.rows) {
      if (tokens.has(step.token)) repeated.add(step.token);
      tokens.add(step.token);
    }
    for (const match of comparison.rows) {
      const {row_id,token}=match.step;
      if (repeated.has(token)) continue;
      matches.set(rowKey({group_id:group.id,row_id,step_token:token}),match);
    }
  }
  return {byGroup,matches,bodies};
}

function measurementsFor(data:WorksheetDrafts|undefined, word:WorksheetWord|undefined,
    matches:ReturnType<typeof worksheetComparisons>['matches'], projection:Map<string,Entry>, blocked:Set<string>) {
  const records=new Map<string,WorksheetMeasurement>();
  if (!data?.measurements?.length) return records;
  const versions=new Map(data.rows.map(row=>[rowKey(row),row.version]));
  const current=new Set<string>();
  for (const row of data.measurements) {
    const key=rowKey(row);
    // Even two different sources for the same step must not count twice or
    // supply a baseline for another step.
    if (records.has(key)) {
      current.delete(key);
      continue;
    }
    records.set(key,row);
    const match=matches.get(key);
    const entry=projection.get(key);
    if (row.status!=='confirmed' || row.outcome==='pending' || blocked.has(key) ||
        !word?.basis || row.basis!==word.basis || !match || match.unmatched ||
        match.differences.includes(2) || match.step.execution_issue ||
        (entry?.saved?.version ?? 0)!==(versions.get(key) ?? 0) || entry?.needsRefresh || entry?.status ||
        entry && !row.adopted && (entry.value.basis!==word.basis || entry.value.base_result!==match.values[4] ||
          entry.value.base_comment!==match.values[5] || resultState(entry.saved).review)) continue;
    current.add(key);
  }
  for (const [key,row] of records) {
    // ΔR requires its own initial, including the original absence of a draft (v0).
    const initial=row.baseline;
    const valid=current.has(key) && (!initial || (current.has(rowKey(initial)) &&
      (versions.get(rowKey(initial)) ?? 0)===initial.draft_version));
    records.set(key,valid || row.status==='review'?row:{...row,status:'review'});
  }
  return records;
}

export function worksheetProgress(plan:WorksheetPlan, word:WorksheetWord|undefined, data:WorksheetDrafts|undefined,
    projection:Map<string,Entry>, blocked:Set<string>, comparisons=worksheetComparisons(plan,word)) {
  const measurements=measurementsFor(data,word,comparisons.matches,projection,blocked);
  const measurementFor=(key:string)=>measurements.get(key);
  const professional=(key:string)=>measurementFor(key)?.status==='confirmed';
  // A stale or incomplete specialist result cannot revert to a normal suggestion.
  const reserved=measurements.size ? new Set([...blocked,...measurements.keys()]) : blocked;
  const groups=new Map<string,GroupProgress>();
  // Readbacks describe this Word version. They never supply editable entries,
  // suggestions or signing authority, even if the draft store has no rows.
  const readbacks=new Map<string,NonNullable<WorksheetWord['body_receipts']>[number]>();
  for (const [key,receipt] of comparisons.bodies) {
    const entry=projection.get(key);
    const match=comparisons.matches.get(key);
    if (!match || match.unmatched || !receipt.written || entry?.status || entry?.needsRefresh ||
        receipt.draft_version!==(entry?.saved?.version ?? null) ||
        entry?.saved && (!entry.saved.body_written || entry.saved.word_state==='conflict')) continue;
    readbacks.set(key,receipt);
  }
  const counts:Counts={total:0,signed:0,written:0,specialist:0,pending:0};
  const retests=new Set(data?.retest_reviews?.map(rowKey));
  for (const group of plan.groups) {
    const comparison=comparisons.byGroup.get(group.id)!;
    const targets=word && data?.adoption && groupTargets(group,comparison,word,projection,reserved,professional,retests);
    const total=group.rows.length;
    let signed=0, written=0, specialist=0, hasFailure=false;
    for (const item of targets ?? []) {
      const inWord=item.bodyWritten || readbacks.has(item.key);
      if (inWord) written++;
      if (!item.signed) continue;
      signed++;
      if (professional(item.key)) {
        const measurement=measurementFor(item.key);
        if (measurement?.adopted) {
          if (!inWord) written++;
        } else specialist++;
        if (measurement?.outcome==='fail') hasFailure=true;
      } else {
        const state=resultState(projection.get(item.key)?.saved);
        if (state.written && !inWord) written++;
        if (state.outcome==='fail') hasFailure=true;
      }
    }
    const pending=total-signed;
    groups.set(group.id,{comparison,targets,hasFailure,counts:{total,signed,written,specialist,pending}});
    counts.total+=total;
    counts.signed+=signed;
    counts.written+=written;
    counts.specialist+=specialist;
    counts.pending+=pending;
  }
  return {groups,counts,measurementFor,reserved,readbacks};
}
