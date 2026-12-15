import type {WordGroup, WorksheetGroup, WorksheetPlan, WorksheetWord} from '../../api/resultsWorksheet';
import type {StepLink} from './stepLink';

export const columnNames = ['Step', 'Test', 'Requirement', 'Step Description', 'Result', 'Comment'];

export function locateTarget(plan: WorksheetPlan, target: StepLink | null) {
  if (!target || target.projectId !== plan.project_id || target.matrix !== plan.matrix_id) return;
  const groups = plan.groups.filter(group => group.id === target.group);
  if (groups.length !== 1) return;
  const group = groups[0];
  const rows = group.rows.filter(row => row.row_id === target.row && row.token === target.token);
  if (rows.length === 1) return {group, row: rows[0]};
}

const normalized = (value: string) => value.trim().replace(/\s+/g, ' ').toLowerCase();
const labelOf = (value: string) => normalized(value).replace(/^(?:group\s+)?#?/, '');
// The Office adapter already checks heading aliases and column order.
function supported(group: WordGroup) {
  return group.headers.length === 6;
}

// The document has no stable Matrix row IDs. Ambiguous rows stay in their
// original table and cannot supply even a displayed verdict for a plan step.
export function compareGroup(plan: WorksheetPlan, group: WorksheetGroup, word?: WorksheetWord) {
  const label = labelOf(group.label);
  const sources = word?.groups.filter(item => labelOf(item.label) === label) ?? [];
  const source = sources.length === 1 && supported(sources[0]) &&
    plan.groups.filter(item => labelOf(item.label) === label).length === 1 ? sources[0] : undefined;
  const headers = source?.headers ?? columnNames;
  const hasWord = !!word && (word.status === 'current' || word.status === 'changed' || word.groups.length > 0);
  const rows = group.rows.map(step => {
    const baseline = [step.token, step.test, step.requirement, step.description, '', ''];
    const candidates = source?.rows.filter(cells => cells[0]?.trim() === step.token) ?? [];
    const original = candidates.length === 1 && candidates[0].length === 6 &&
      group.rows.filter(other => other.token === step.token).length === 1 &&
      normalized(candidates[0][1]) === normalized(step.test) ? candidates[0] : undefined;
    const differences = original ? baseline.flatMap((field,i) =>
      i < 4 && field !== original[i] ? [i] : []) : [];
    return {step, baseline, values: original ?? baseline, differences, unmatched: hasWord && !original};
  });
  const uncertain = hasWord && (!source || source.rows.length !== rows.length ||
    rows.some(row => row.unmatched));
  const planLabels = new Set(plan.groups.map(item => labelOf(item.label)));
  const extra = word?.groups.filter(item => !planLabels.has(labelOf(item.label))) ?? [];
  return {headers, rows, uncertain, sources, extra};
}
