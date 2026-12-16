import {runtimeLocalStorage} from "../../runtimeEnvironment";
import type { FolderAnalysis, FolderReview, FolderSection, ReportTable } from '../../api/mechanicalSummary';
export const informationFields = ['LTR', 'Test Date', 'Tested By', 'Amb Temp. and Rel. Hum.', 'Test Equipment ID', 'Test Condition', 'Item/Process', 'Remark'];
export const qualitative = (section: FolderSection) => ['qualitative', 'polarisation', 'protection'].includes(section.kind);
export function tableReady(table: ReportTable): boolean {
  return Boolean(table.title.trim() && table.samples.length && table.columns.length &&
    (!table.diagonal || table.samples.length === table.columns.length) &&
    table.results.length === table.samples.length && table.results.every((row, i) => row.length === table.columns.length &&
      row.every((value, j) => table.diagonal && i !== j ? value === '' : ['Pass', 'Fail', 'N/A'].includes(value))));
}
export function validTable(table: ReportTable, section: FolderSection): boolean {
  return tableReady(table) && table.samples.length <= 100 && table.columns.length <= 12 &&
    [...table.samples, ...table.columns].every(label => label.trim() && label.length <= 500) &&
    (!table.curves.length || (table.curves.length === table.samples.length &&
      table.curves.every(curve => section.raw_curves?.includes(curve))));
}

export function sectionReady(section: FolderSection): boolean {
  if (qualitative(section)) return Boolean(section.kind !== 'qualitative' && section.qualitative_confirmed && section.tables.length && section.tables.length <= 12 && section.tables.every(t => validTable(t, section)));
  return Boolean(section.rows.length && section.rows.every(row => row.sample.trim()) &&
    (!section.force_fields.length || section.force_fields.includes(section.force_field)));
}
export function reviewReady(analysis: FolderAnalysis): boolean {
  return !analysis.errors.length && analysis.sections.length > 0 && analysis.sections.every(sectionReady);
}

export function reviewHint(section: FolderSection): string {
  if (sectionReady(section)) return 'Ready';
  if (section.kind === 'qualitative') return 'Select test type';
  if (qualitative(section)) {
    if (!section.tables.length) return 'Report layout required';
    if (section.tables.length > 12) return 'Keep up to 12 report tables';
    if (section.tables.some(t => !validTable(t, section))) return 'Check labels, results and curve mapping';
    return 'Confirm layout and results';
  }
  if (!section.rows.length) return 'No matching measurements. Check the source record.';
  const count = section.rows.filter(row => !row.sample.trim()).length;
  if (count) return count === 1 ? '1 sample ID needed' : count + ' sample IDs needed';
  return 'Select the recorded hold-force field';
}

export function reviewFor(analysis: FolderAnalysis): FolderReview {
  return { project: analysis.project, sections: Object.fromEntries(analysis.sections.map(section => [section.id, {
    information: section.information,
    ...(qualitative(section) ? { kind: section.kind, tables: section.tables, qualitative_confirmed: section.qualitative_confirmed === true } : {
      rows: section.rows.map(({ curve, sample, colour, part }) => ({ curve, sample, colour, part })),
      ...(section.force_field ? { force_field: section.force_field } : {}), withdraw_magnitude: section.withdraw_magnitude,
    }),
  }])) };
}
const storageKey = (project: string) => `connlab.mechanical-folder.v1.${project}`;
export function savedReview(analysis: FolderAnalysis): FolderReview | undefined {
  if (!analysis.project) return undefined;
  try {
    const stored: FolderReview = JSON.parse(runtimeLocalStorage.getItem(storageKey(analysis.project)) || 'null');
    if (!stored || stored.project !== analysis.project || typeof stored.sections !== 'object') return undefined;
    const sections = Object.fromEntries(analysis.sections.filter(s => stored.sections[s.id]).map(s => [s.id, stored.sections[s.id]]));
    return Object.keys(sections).length ? { project: analysis.project, sections } : undefined;
  } catch { return undefined; }
}
export function saveReview(analysis: FolderAnalysis): boolean {
  if (!analysis.project) return false;
  try { runtimeLocalStorage.setItem(storageKey(analysis.project), JSON.stringify(reviewFor(analysis))); return true; }
  catch { return false; }
}
export function resizeTable(table: ReportTable, samples: string[], columns: string[], diagonal = table.diagonal): ReportTable {
  return { ...table, samples, columns, diagonal, curves: [], results: samples.map((sample, i) => columns.map((column, j) => {
    if (diagonal && i !== j) return '';
    return table.results[table.samples.indexOf(sample)]?.[table.columns.indexOf(column)] || '';
  })) };
}

// A rescan can reorder sources and curves. Carry editable fields only, never measured data.
export function restoreDraft(previous: FolderAnalysis, fresh: FolderAnalysis): FolderAnalysis {
  if (!fresh.project || previous.project !== fresh.project) return fresh;
  const sections = fresh.sections.map(section => {
    const matches = previous.sections.filter(old => old.id === section.id && old.source === section.source &&
      old.sheet === section.sheet && old.sha256 && old.sha256 === section.sha256);
    if (matches.length !== 1) return section;
    const old = matches[0];
    if (old.kind !== section.kind && !(section.type_required && qualitative(old))) return section;
    if (qualitative(section)) {
      const curves = section.raw_curves ?? [];
      if (!curves.length || curves.length !== old.raw_curves?.length ||
          curves.some((curve, i) => curve !== old.raw_curves?.[i])) return section;
      return { ...section, kind: old.kind, name: old.name, tables: old.tables,
        information: old.information, qualitative_confirmed: old.qualitative_confirmed };
    }
    const byCurve = new Map(old.rows.map(row => [row.curve, row]));
    const curves = new Set(section.rows.map(row => row.curve));
    if (!curves.size || curves.size !== section.rows.length || byCurve.size !== old.rows.length ||
        curves.size !== byCurve.size || section.rows.some(row => !row.curve || !byCurve.has(row.curve))) return section;
    const rows = section.rows.map(row => {
      const { sample, colour, part } = byCurve.get(row.curve)!;
      return { ...row, sample, colour, part };
    });
    return { ...section, rows, information: old.information, withdraw_magnitude: old.withdraw_magnitude,
      force_field: section.force_fields.includes(old.force_field) ? old.force_field : section.force_field };
  });
  return { ...fresh, sections };
}
