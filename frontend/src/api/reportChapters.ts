import { requestBlobResponse, requestJson } from './client';
import type { ReportAuthoringState, ReportMatrixStep, ReportProjectInformation } from './reportAuthoring';
import type { PhotoPlan } from './sampleGallery';
import type { WordingContext } from './reportWording';

export type ScopeStep = Pick<ReportMatrixStep, 'group_id' | 'row_id' | 'step_token'>;
export type ConclusionDetails = {
  kind?: 'interim'|'retest'|'measurement'; cutoff_date?:string; retest_scope?:string; change?:string;
  source_id?:string; locator?:string; airflow_limit?:string; preconditioning?:string; result_id?:string; rise_relation?:'≤'|'<';
  preconditioning_origin?:'received'|''; sample_ids?:string[]; received_samples_confirmed?:boolean;
};
export type ConclusionReview = { scope: ScopeStep[]; source_ids: string[]; note: string; details?:ConclusionDetails };
export type CellLayout = { span: number; merge?: string | null };
export type ParagraphBlock = {
  id: string; kind: 'paragraph'; text: string; editable: boolean;
  structural_editable?: boolean; source_ids?: string[]; layout_spacer?: boolean;
};
export type ReportHeaderField = ParagraphBlock & {
  label: string; header_area: 'first' | 'continuation'; header_variant: string; field_key: string;
  linked_field_id?: string; linked_prefix?: string; linked_suffix?: string;
  report_number_alias?:boolean;
};
export type SampleColumn = {
  id:string; label:string; hidden:boolean; width:number | null; values?:string[] | null;
  role:'description'|'part'|'lot'|'base'|'plating'|'lubricant'|'housing'|'custom';
};
export type SampleGridState = { row_ids:string[]; columns:SampleColumn[]; locked?:string; warning?:string };
export type TablePosition = {row:number; column:number};
export type TableDifference = TablePosition & {proposed:string; impact?:string; protected?:boolean};
export type ReportTableNote = {id:string; text:string; editable:boolean; marker?:string; links?:TablePosition[]; pattern_id?:string};
export type MethodImage = {id:string; editable:boolean; row:number; preview?:string; content?:string};
export type MethodFigure = {id:string; caption:string; editable:boolean; images:MethodImage[]};
export type ChapterBlock = ParagraphBlock | ReportHeaderField |
  { id: string; editable: boolean; kind: 'table'; protection?:(string|null)[][]; method_aliases?:string[][]; notes?:ReportTableNote[]; figures?:MethodFigure[]; differences?:TableDifference[]; sample_grid?:SampleGridState; rows: string[][]; layout: CellLayout[][]; editable_cells: boolean[][] };
export type HeaderSources = {
  source_sha256:string; basic_confirmed:boolean; pending:boolean;
  project:{report_number:string;title:string;requestor:string};
  schedule:{start:string;end:string;report_date:string}|null;
  word_values?:Record<string,string>;
  editable_word_fields?:Partial<Record<'title'|'requestor',string>>;
  leader:string; approver:{name:string;title:string}; needs_word_review?:string[];
};
export type ResultIssue = {
  group_id:string; group_label:string; row_id:string; step_token:string;
  test_item:string; reason:string; code?:string;
};
export type NoteArea = {report_notes?:ReportTableNote[];notes_issue?:string};
export type ReportChapter = NoteArea & { table_notice?:string; purpose_suggestions?:{label:string; text:string}[]; header?:HeaderSources; id: string; number: number | null; title: string; blocks: ChapterBlock[]; plan_changed?: boolean;
  matrix_id?:string;matrix_revision?:number;
  wording?: WordingContext;
  archive_revision?: {table_id: string; row_index: number; revision_level: string};
  fact_notes?: string[];
  fact_sources?: string[];
  inspection_suggestion?: string;
  result_issues?: ResultIssue[];
  body_conflicts?: import('./reportPreview').BodyConflict[];
  result_photos?: (NoteArea & {group_label:string; group_id?:string; photo_plan?:PhotoPlan; issue?:string})[];
  result_photos_warning?: string;
  conclusion_conflict?: string;
  review?: ConclusionReview & {status: 'current' | 'stale' | 'unreviewed'} };
export type ChapterEdit = { notes?:ReportTableNote[]; figures?:MethodFigure[]; keep?:TablePosition[]; sample_grid?:SampleGridState; id: string; pattern_id?: string; text?: string; paragraphs?: string[]; rows?: string[][];
  table_after?: string[][]; layout?: CellLayout[][] };
export type MethodSource = {
  block_id:string; row:number; columns:number[]; source_name:string; source_sha256:string; source_title:string; source_row:number;
};
export type ChapterPattern = { kind?: 'method_table'; id?: string; chapter: number; name: string; text: string; conditions: string;
  source_name: string; source_title: string; source_sha256: string; rows: string[][] | null; layout: CellLayout[][] | null };

const base = (projectId: string) => '/api/projects/' + encodeURIComponent(projectId) + '/report-workspace/authoring';
const path = (projectId: string, outputId: string) => base(projectId) + '/outputs/' + encodeURIComponent(outputId) + '/chapters';

export function getReportChapters(projectId: string, outputId: string, revision: number): Promise<{
  chapters:ReportChapter[]; output_id:string; revision:number; information?:ReportProjectInformation;
}> {
  type Summary = Omit<ReportProjectInformation, 'template_url'> & {template_sha256:string|null};
  return requestJson<{ chapters: ReportChapter[]; output_id: string; revision: number; information?: Summary }>(
    path(projectId, outputId) + '?expected_revision=' + revision
  ).then(({information, ...outline}) => {
    const checksum = information?.template_sha256;
    return {...outline, information: information && {...information,
      template_url: checksum ? base(projectId)+'/project-information/template/'+encodeURIComponent(checksum) : null}};
  });
}

export function previewConclusion(projectId: string, outputId: string, expected_revision: number, scope: ScopeStep[], details?:ConclusionDetails) {
  return requestJson<{text:string; warnings?:string[]; wording?:WordingContext}>(path(projectId, outputId) + '/conclusion-preview', {
    method: 'POST', body: JSON.stringify({expected_revision, scope, details}),
  });
}

export function saveWordChapter(projectId: string, outputId: string, expected_revision: number, chapter_id: string,
                                edits: ChapterEdit[], review?: ConclusionReview, method_sources?: MethodSource[],
                                header_source_sha256?: string, draft_scope?: Pick<ConclusionReview, 'scope'|'details'>) {
  return requestJson<ReportAuthoringState>(path(projectId, outputId), {
    method: 'POST', body: JSON.stringify({ expected_revision, chapter_id, edits, review, method_sources, header_source_sha256, draft_scope }),
  });
}

export function getChapterPatterns(projectId: string, number: number) {
  return requestJson<ChapterPattern[]>(base(projectId) + '/chapter-patterns?chapter=' + number);
}

export function inspectChapterPatterns(projectId: string, number: number, files: File[]) {
  const body = new FormData();
  body.set('chapter', String(number));
  files.forEach(file => body.append('files', file));
  return requestJson<ChapterPattern[]>(base(projectId) + '/chapter-patterns/inspect', { method: 'POST', body });
}

export function saveChapterPattern(projectId: string, pattern: ChapterPattern) {
  return requestJson<ChapterPattern>(base(projectId) + '/chapter-patterns', { method: 'POST', body: JSON.stringify(pattern) });
}

export type StandaloneReportHeader = { source_sha256: string; chapter: ReportChapter };

export function inspectStandaloneReportHeader(file: File) {
  const body = new FormData();
  body.set('file', file);
  return requestJson<StandaloneReportHeader>('/api/tools/report-header/inspect', { method: 'POST', body });
}

export function saveStandaloneReportHeader(file: File, checksum: string, edits: ChapterEdit[]) {
  const body = new FormData();
  body.set('file', file);
  body.set('source_sha256', checksum);
  body.set('edits', JSON.stringify(edits));
  return requestBlobResponse('/api/tools/report-header/copy', { method: 'POST', body });
}

export type ReportTableChange = { chapter_id:string; edits:ChapterEdit[]; method_sources:MethodSource[] };
export function saveReportTables(projectId:string, outputId:string, expected_revision:number, chapters:ReportTableChange[]) {
  return requestJson<ReportAuthoringState>(path(projectId,outputId) + '/tables', {
    method:'POST', body:JSON.stringify({expected_revision,chapters},(key,value)=>key==='preview'?undefined:value),
  });
}
