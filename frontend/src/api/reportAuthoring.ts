import {boundResourceUrl} from './runtime';
import {previewWhenReady} from './reportPreviewRead';
import {resultChanged} from './reportEvidenceChanges';
import type { ChapterEdit, ReportChapter } from './reportChapters';
import { appendPhotoPlan, type PhotoPlan } from './sampleGallery';
import { requestJson, requestBlobResponse, type EquipmentListOneClickResult } from "./client";
import type { ReportAssemblyPlan } from './reportAuthoringBatch';
import type { ReportDeliveryOperation } from './reportAuthoringDelivery';

export type ReportSourceRole = "original" | "layout_reference" | "specification" | "temperature" | "cr" | "mechanical" | "photo" | "evidence" | "tools_result_package";
export type ReportSource = {
  source_id: string; role: ReportSourceRole; file_name: string; sha256: string;
  size_bytes: number; created_at: string; report_dl: string; download_url: string;
};
export type ReportMapping = {
  mapping_id: string; source_id: string; kind: "specification" | "identity" | "temperature" | "cr" | "mechanical" | "photo" | "acceptance";
  label: string; source_locator: string; value: string; status: "pending" | "confirmed"; reason: string;
  group_id: string; row_id: string; step_token: string; sample_ids: string[];
  matrix_id: string; confirmed_by: string; confirmed_at: string;
  report_text?: string;
  fact_role?: 'unspecified' | 'specification_number' | 'revision' | 'revision_date' | 'authorization_date';
  report_target?: ReportFactTarget | null;
};
export type ReportFactTarget = { part: string; paragraph: number; sha256: string };
export type ReportFactLocation = { text: string; target: ReportFactTarget };
export const getReportFactTargets = (projectId: string, outputId: string, revision: number, oldText: string) =>
  requestJson<ReportFactLocation[]>(base(projectId) + `/outputs/${encodeURIComponent(outputId)}/fact-targets?expected_revision=${revision}&old_text=${encodeURIComponent(oldText)}`);
export type ReportAuthoringOutput = {
  output_id: string; file_name: string; status: string; operation: string; issues: string[];
  download_url: string; base_source_id: string;
  artifact?: { sha256: string };
  parent_output_id?: string;
  photo_plan?: { plan_id: string; output_sha256: string; matrix_id: string; confirmed_by: string; assignments: ConfirmedPhotoAssignment[] };
  visual_preview?: ReportVisualPreviewRecord;
  evidence?: {
    project_information?: {
      mode: 'standard' | 'similar' | 'update';
      template: { file_name: string } | null;
      template_origin?: { file_name: string; directory: string | null };
    };
    chapter?: number;
    affected_chapters?: number[];
    result_id?: string; equipment_source_id?: string | null; references_text?: string | null; selection_sha256?: string | null;
    equipment_seed_ids?: string[];
    statistics?: Extract<EquipmentListOneClickResult, { status: "completed" }>["statistics"] & {
      calibration_notes?: Record<string, string>;
      cell_issues?: Record<string, Partial<Record<'item' | 'manufacturer' | 'last_calibration' | 'calibration_due', string>>>;
    };
  };
};
export type ReportMatrixStep = { group_id: string; row_id: string; group_label: string; test_item: string; step_token: string };
export type LiveVersion = {output_id:string;created_at:string;reason:string;sha256:string;file_name?:string;can_restore?:boolean;archive_name?:string};
export type InternalReportVersion = {
  revision:number; output_id?:string; label:string; source:string; created_at?:string; file_name:string;
  sha256:string; can_restore:boolean; can_compare?:boolean; issued:boolean;
};
type ReleaseAccess = {
  issued?:boolean; protection_reason?:string; can_revise?:boolean;
};
export type LiveReport = ReleaseAccess & {
  internal?:boolean; current_workspace?:boolean; structured_content?:boolean; generated_current?:boolean; generated_name?:string; generation_id?:string;
  generated_working_copy?:boolean;
  migration_required?:boolean; has_retained?:boolean; can_rollback?:boolean; legacy_adoptable?:boolean; template_unavailable?:boolean;
  content_migration_available?:boolean; legacy_template_allowed?:boolean;
  checked_generation_id?:string; imported_revision?:boolean; filename_review?:boolean;
  history?:InternalReportVersion[];
  status:'preparing'|'new'|'current'|'choose'|'legacy'|'folder'|'blocked'|'changed';
  message:string; file_name:string; protected:boolean; versions:LiveVersion[]; legacy_purpose:string;
  can_create?:boolean; creation_review?:string; worksheet_review?:string; creation_replace_sha256?:string; replacement_pending?:boolean; replacement_changed?:boolean;
  busy?:boolean; can_restore_missing?:boolean; selected_legacy?:boolean;
  legacy_source?:{file_name:string;source_sha256:string;source_mode:string}|null;
  customer_target?:{file_name:string;sha256:string}|null;
};
export type ReportAuthoringState = {
  live?: LiveReport;
  project_id: string; revision: number; sources: ReportSource[]; mappings: ReportMapping[];
  base_source_id: string | null; outputs: ReportAuthoringOutput[];
  context: { dl_number: string; matrix_id: string; steps: ReportMatrixStep[] };
  results?: ReportResult[];
  customer_outputs?: CustomerReportOutput[];
  applied_result_ids?: string[];
  assembly_plan?: ReportAssemblyPlan | null;
  delivery?: ReportDeliveryOperation | null;
};
export type ReportMappingInput = Omit<ReportMapping, "mapping_id" | "matrix_id" | "confirmed_at" | "confirmed_by"> & {
  expected_revision: number; mapping_id?: string; confirmed_by?: string;
};
const base = (projectId: string) => `/api/projects/${encodeURIComponent(projectId)}/report-workspace/authoring`;
export type ReportCandidate = {
  candidate_id:string; file_name:string; relative_path:string; report_number:string; title:string; modified_at:string;
  origin:'project'|'materials'|'projects';
};
export type CandidateScope = 'project'|'library';
export type CandidateFilters = {product_series:string;test_type:string;standard:string;report_number:string};
export type CandidatePage = {items:ReportCandidate[];warnings:string[];total:number;next_offset:number|null};

export function findReportCandidates(projectId:string,scope:CandidateScope,filters:CandidateFilters,offset:number) {
  const query = new URLSearchParams({scope,...filters,offset:String(offset),limit:'20'});
  return requestJson<CandidatePage>(base(projectId) + '/report-candidates?' + query);
}

export function retainReportCandidate(projectId:string,request:{scope:CandidateScope;candidate_id:string;expected_revision:number;for_content_review?:boolean}) {
  return requestJson<{source_id:string;revision:number}>(base(projectId) + '/report-candidates/retain',{
    method:'POST',body:JSON.stringify(request),
  });
}

export type ReportProjectInformation = {
  startup_signature: string; purpose_revision: number;
  suggested_purpose: string; resolved_purpose: string; template_url: string | null;
  template_name: string | null;
  template_error: string | null;
  fields: { label: string; value: string }[];
  basic_confirmed: boolean;
  matrix_ready: boolean;
  update_available: boolean;
  warnings: string[];
};

export type TableFormatRequest = { expected_revision:number; output_id:string; output_sha256:string };
export type TableFormatPreview = { cells:number; preview_sha256:string };

export const previewTableFormat = (projectId:string, request:TableFormatRequest) =>
  requestJson<TableFormatPreview>(base(projectId) + '/table-format/preview', {
    method:'POST', body:JSON.stringify(request),
  });

export const applyTableFormat = (projectId:string, request:TableFormatRequest & {preview_sha256:string}) =>
  requestJson<ReportAuthoringState>(base(projectId) + '/table-format/apply', {
    method:'POST', body:JSON.stringify(request),
  });

export type ReportPreparationRequest = { expected_revision: number } & (
  | { mode: 'standard'; output_id?:string }
  | { mode: 'similar'; source_id: string; output_id?:string }
  | { mode:'import'; source_id?:string; output_id:string }
  | { mode: 'update'; output_id: string; scope?: 'samples' }
);

export type ReportChangeField = {
  id: string; label: string; current: string; proposed: string; default: boolean; requires?: string[];
};
export type ReportChange = ReportChangeField & {
  chapter?: number; fields?: ReportChangeField[];
  sample_target?:number; sample_source?:number; sample_label?:string; sample_target_label?:string;
};

export type ReportPreparationPreview = {
  startup_signature: string; purpose_revision: number; requires_review: boolean;
  source_name: string;
  preview_sha256: string;
  changes: ReportChange[];
  warnings: string[];
  equipment?: { current_ids: string[]; imported_ids: string[] };
};

export const openReportTemplate = (url:string) => requestJson<unknown>(url,{method:'POST'});

export const getReportProjectInformation = (projectId: string) =>
  requestJson<ReportProjectInformation>(base(projectId) + '/project-information');

export function previewReportPreparation(projectId:string,request:ReportPreparationRequest) {
  return requestJson<ReportPreparationPreview>(base(projectId) + '/project-information/preview', {
    method: 'POST', body: JSON.stringify(request),
  });
}

export const applyReportPreparation = (projectId: string, request: ReportPreparationRequest & {
  preview_sha256: string; selected: string[]; confirm_replace?:boolean; initialize?:boolean; confirm_equipment_replace?:boolean;
}) => requestJson<ReportAuthoringState>(base(projectId) + '/project-information/apply', {
  method: 'POST', body: JSON.stringify(request),
});


export type PickedTemplate = {
  state:ReportAuthoringState; preview:ReportPreparationPreview;
  selected:string[]; requires_confirmation:boolean; unchanged:boolean;
} & ({mode:'standard';source_id:null}|{mode:'similar';source_id:string});
export const pickReportSource = (projectId:string,revision:number) =>
  requestJson<PickedTemplate | null>(base(projectId) + '/live/pick-source', {
    method:'POST',body:JSON.stringify({expected_revision:revision}),
  });
export const syncLiveReport = (projectId:string) =>
  requestJson<ReportAuthoringState>(base(projectId) + '/live/sync?internal=true', {method:'POST'});
export const saveDraftReportName = (projectId:string, expected_revision:number, output_id:string, title:string) =>
  requestJson<ReportAuthoringState>(base(projectId) + '/live/draft-name', {
    method:'POST',body:JSON.stringify({expected_revision,output_id,title}),
  });
export const getLiveStatus = (projectId:string) =>
  requestJson<ReleaseAccess & {revision:number;status:string;message:string;busy?:boolean;protected?:boolean;file_name?:string;can_create?:boolean;creation_review?:string; worksheet_review?:string;creation_replace_sha256?:string; replacement_pending?:boolean; replacement_changed?:boolean}>(base(projectId) + '/live/status');
export type LiveAction = 'begin'|'create'|'backup'|'restore'|'preview'|'folder'|'migrate';
export const liveReportAction = (projectId:string, action:LiveAction, revision:number, outputId?:string, creationReview?:string, replaceSha256?:string, worksheetReview?:string) =>
  requestJson<ReportAuthoringState>(base(projectId) + '/live/' + action, {
    method:'POST',body:JSON.stringify({expected_revision:revision,output_id:outputId,creation_review:creationReview,replace_sha256:replaceSha256,worksheet_review:worksheetReview}),
  });

type ReportRevisionSource = { expected_revision: number; output_id: string; revision_level?: string };
export type ReportRevisionPreview = {
  preview_sha256: string;
  current_level: string;
  next_level: string;
  source_file_name: string;
  target_file_name: string;
  customer_file_name: string;
  dates_tested: string;
};
export type InitialReportRevision = {
  table_id: string;
  row_index: number;
  description: string;
  release_date: string;
};
type InitialReportRevisionInput = Pick<ReportRevisionSource, 'expected_revision' | 'output_id'> & {
  description: string;
  revision_date: string;
};
type CreateReportRevision = ReportRevisionSource & {
  preview_sha256: string;
  affected_pages: string;
  description: string;
  revision_date: string;
  dates_tested?: string;
};

export const previewReportRevision = (projectId: string, request: ReportRevisionSource) =>
  requestJson<ReportRevisionPreview>(base(projectId) + '/live/revision/preview', {
    method: 'POST', body: JSON.stringify(request),
  });
export const createReportRevision = (projectId: string, request: CreateReportRevision) =>
  requestJson<ReportAuthoringState>(base(projectId) + '/live/revision/create', {
    method: 'POST', body: JSON.stringify(request),
  });

type ReportRevisionArchiveSelection = Pick<ReportRevisionSource, 'expected_revision' | 'output_id'> & {revision_level: string};
export type ReportRevisionArchivePreview = {
  internal?:boolean;
  preview_sha256: string;
  revision_level: string;
  prior_level: string;
  prior_file_name: string;
  files: string[];
};

export const previewReportRevisionArchive = (projectId: string, request: ReportRevisionArchiveSelection) =>
  requestJson<ReportRevisionArchivePreview>(base(projectId) + '/live/revision/archive/preview', {
    method: 'POST', body: JSON.stringify(request),
  });
export const archiveReportRevision = (projectId: string, request: ReportRevisionArchiveSelection & {preview_sha256: string}) =>
  requestJson<ReportAuthoringState>(base(projectId) + '/live/revision/archive', {
    method: 'POST', body: JSON.stringify(request),
  });

export const saveInitialReportRevision = (projectId: string, request: InitialReportRevisionInput) =>
  requestJson<ReportAuthoringState>(base(projectId) + '/live/revision/initial', {
    method: 'POST', body: JSON.stringify(request),
  });

export const downloadReportDraft = (projectId: string, request: Pick<ReportRevisionSource, 'expected_revision' | 'output_id'>) =>
  requestBlobResponse(base(projectId) + '/live/revision/draft', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(request),
  });

export const getReportAuthoring = (projectId: string) => requestJson<ReportAuthoringState>(base(projectId));
export function reviewHistoricalReport(projectId: string, file: File, revision: number) {
  const body = new FormData();
  body.set("file", file);
  body.set("expected_revision", String(revision));
  return requestJson<{source_id: string; revision: number}>(base(projectId) + "/reference-review", {
    method: "POST", body,
  });
}

export function cancelHistoricalReportReview(projectId: string, sourceId: string) {
  return requestJson<{cancelled: boolean}>(base(projectId) + "/reference-review/" + encodeURIComponent(sourceId), {
    method: "DELETE",
  });
}

export function uploadReportSource(projectId: string, file: File, role: ReportSourceRole, revision: number) {
  const body = new FormData(); body.set("file", file); body.set("role", role); body.set("expected_revision", String(revision));
  return requestJson<ReportAuthoringState>(base(projectId) + "/sources", { method: "POST", body });
}
export async function uploadTemperatureResultsFolder(projectId: string, files: readonly File[], revision: number) {
  const rootFiles = files.filter(file => file.webkitRelativePath.split('/').length === 2);
  const manifest = rootFiles.find(file => file.name === 'manifest.json');
  if (!manifest || manifest.size > 8 * 1024 * 1024) {
    throw new Error('Choose the Temperature Rise results folder containing manifest.json.');
  }
  let entries: { kind?: unknown; sources?: { entry?: string }[]; summary?: { entry?: string } } | null;
  try {
    entries = JSON.parse(await manifest.text());
  } catch {
    throw new Error('The analysis settings could not be read. Choose the original Temperature Rise results folder.');
  }
  const source = rootFiles.find(file => file.name === entries?.sources?.[0]?.entry);
  const summary = rootFiles.find(file => file.name === entries?.summary?.entry);
  if (entries?.kind !== 'temperature' || !source || !summary) {
    throw new Error('Choose a complete Temperature Rise results folder with its original data, Excel and analysis settings.');
  }
  const body = new FormData();
  body.set('manifest', manifest);
  body.set('source', source);
  body.set('summary', summary);
  body.set('expected_revision', String(revision));
  return requestJson<ReportAuthoringState>(base(projectId) + '/sources/temperature-results-folder', { method: 'POST', body });
}

export const saveReportMapping = (projectId: string, mapping: ReportMappingInput) =>
  requestJson<ReportAuthoringState>(base(projectId) + "/mappings", { method: "POST", body: JSON.stringify(mapping) });
export const selectReportBase = (projectId: string, sourceId: string, revision: number, confirmReplace?: boolean) =>
  requestJson<ReportAuthoringState>(base(projectId) + "/base", { method: "POST", body: JSON.stringify({ source_id: sourceId, expected_revision: revision, confirm_replace:confirmReplace }) });
export const reportSourceDownloadUrl = (projectId:string, sourceId:string) =>
  (import.meta.env.VITE_API_BASE_URL ?? '') + boundResourceUrl(base(projectId) + '/sources/' + encodeURIComponent(sourceId) + '/download');
export const downloadReportArtifact = (url: string, signal?:AbortSignal) =>
  signal ? requestBlobResponse(url,{signal}) : requestBlobResponse(url);
export const downloadReportVersion = (projectId:string, outputId:string) =>
  downloadReportArtifact(base(projectId) + `/outputs/${encodeURIComponent(outputId)}/download`);
export const openReportOutput = (projectId: string, outputId: string) =>
  requestJson<{ status: 'opened' }>(base(projectId) + `/outputs/${encodeURIComponent(outputId)}/open`, { method: 'POST' });

export type ConfirmedPhotoAssignment = { slot_id: string; source_id: string; crop_mode: 'preserve' | 'centre_crop';
  scope?: 'step' | 'sample_overview' | 'project_context';
  accept_context_change?: boolean;
  accept_slot_transform: boolean; group_id: string; row_id: string; step_token: string; sample_ids: string[];
  stage: string; reason: string; reuse_reason: string };
export type ReportDocumentReviewData = {
  output_id: string; output_sha256: string; review_sha256: string; base_role: string; complete: boolean; notice: string;
  regions: { region_id: string; kind: string; text: string; sha256: string; target: ReportFactTarget;
    status: string; reasons: string[]; has_fields: boolean }[];
  region_groups: { region_id: string; kind: string; text: string; sha256: string; status: string; reasons: string[]; paragraph_count: number; region_ids: string[] }[];
  slots: (ReportPhotoSlot & { coverage: string })[];
  figures: { figure_id: string; caption: string; numbers: number[]; slot_ids: string[]; automatic_order: boolean; reason: string }[];
  findings: { code: string; message: string; location: string }[];
  numbering: { ready: boolean; issues: { code: string; message: string; location: string }[];
    replacements: { old: string; new: string; target: ReportFactTarget }[] };
  photo_candidates: { source_id: string; source_sha256: string; file_name: string; warning: string;
    suggestions: { slot_id: string; score: number; hints: string[] }[] }[];
};
export type ReportVisualPreviewRecord = {
  output_sha256: string; artifact: { sha256: string; file_name: string }; status: string; page_count: number;
  pages: { page: number; width: number; height: number; text: string }[]; affected_pages: number[];
  affected_pages_reason: string; changed_locations?: { text: string; pages: number[] }[];
  reviewed_pages?: number[]; reviewed_by?: string;
};
export type DocumentReviewIdentity = { expected_revision: number; output_id: string; output_sha256: string };
export const getReportDocumentReview = (projectId: string, outputId: string, revision: number) =>
  requestJson<ReportDocumentReviewData>(base(projectId) + `/outputs/${encodeURIComponent(outputId)}/document-review?expected_revision=${revision}`);
export const confirmReportPhotoPlan = (projectId: string, request: DocumentReviewIdentity & {
  review_sha256: string; confirmed_by: string; assignments: ConfirmedPhotoAssignment[];
}) => requestJson<ReportAuthoringState>(base(projectId) + '/photos/plan', { method: 'POST', body: JSON.stringify(request) });
export const confirmReportRegions = (projectId: string, request: DocumentReviewIdentity & {
  review_sha256: string; confirmed_by: string;
  decisions: { region_id: string; region_sha256: string; source_id: string; locator: string; reason: string }[];
}) => requestJson<ReportAuthoringState>(base(projectId) + '/document-review/regions', { method: 'POST', body: JSON.stringify(request) });
export const createReportVisualPreview = (projectId: string, request: DocumentReviewIdentity) =>
  requestJson<ReportAuthoringState>(base(projectId) + '/visual-preview', { method: 'POST', body: JSON.stringify(request) });
export const reportVisualPreviewUrl = (projectId: string, outputId: string) => base(projectId) + `/outputs/${encodeURIComponent(outputId)}/visual-preview`;
export const confirmReportVisualPages = (projectId: string, request: DocumentReviewIdentity & {
  preview_sha256: string; pages: number[]; confirmed_by: string; notes: string;
}) => requestJson<ReportAuthoringState>(base(projectId) + '/visual-preview/review', { method: 'POST', body: JSON.stringify(request) });

export const adoptCurrentReportWorkingCopy = (projectId: string, request: {
  expected_revision: number; source_sha256: string; source_mode: string;
}) => requestJson<ReportAuthoringState>(base(projectId) + '/working-copy/adopt', { method: 'POST', body: JSON.stringify(request) });
export const updateWorkingCopyLlcr = (projectId: string, request: {
  expected_revision: number; expected_sha256: string; dataset_revision_id: string;
}) => requestJson<ReportAuthoringState>(base(projectId) + '/working-copy/llcr', { method: 'POST', body: JSON.stringify(request) });
export function updateWorkingCopyEquipment(projectId: string, request: { expected_revision: number; expected_sha256: string },
  input?: { file?: File; referencesText?: string; reportIds?: string[]; catalogSha256?: string; replaceReviewed?: boolean }) {
  const body = new FormData();
  body.set('expected_revision', String(request.expected_revision)); body.set('expected_sha256', request.expected_sha256);
  if (input?.file) body.set('file', input.file);
  if (input?.referencesText) body.set('references_text', input.referencesText);
  if (input?.reportIds) body.set('report_ids', JSON.stringify(input.reportIds));
  if (input?.catalogSha256) body.set('catalog_sha256', input.catalogSha256);
  if (input?.replaceReviewed) body.set('replace_reviewed', 'true');
  return requestJson<ReportAuthoringState | { status: 'source_required'; project_id: string }>(base(projectId) + '/working-copy/equipment', { method: 'POST', body });
}
export type EquipmentCandidate = {
  id: string; category: string; fields: string[]; notice: string;
  can_replace?: boolean; status?: 'matched'|'unmatched'|'incomplete'; expired_today?: boolean;
};
export type EquipmentReview = {
  ids: string[]; catalog_sha256?: string; catalog_error?: string; period?: string; period_issue?: string; conflicts?: string[];
  categories?: string[]; candidates?: EquipmentCandidate[]; selected?: EquipmentCandidate[];
  changes?: (EquipmentCandidate & { can_replace: boolean })[];
};
export const getReportEquipmentSeed = (projectId: string, revision: number, ids?: string[], signal?:AbortSignal, datesTested?:string) =>
  ids !== undefined || datesTested !== undefined ? requestJson<EquipmentReview>(base(projectId) + '/working-copy/equipment/review', {
    method:'POST', body:JSON.stringify({expected_revision:revision, report_ids:ids ?? null, dates_tested:datesTested}), signal,
  }) :
  requestJson<EquipmentReview>(base(projectId) + '/working-copy/equipment?review=true&expected_revision=' + revision);
export function inspectReportEquipmentIds(projectId: string, file: File) {
  const body = new FormData();
  body.set('file', file);
  return requestJson<{ids: string[]}>(base(projectId) + '/working-copy/equipment/inspect', { method: 'POST', body });
}

export type FactPreview = { output_sha256: string; preview_sha256: string; mapping_ids: string[];
  changes: { old: string; new: string; occurrences: number; parts: string[] }[] };
export const previewReportFacts = (projectId: string, outputId: string, mappingIds: string[], revision: number) =>
  requestJson<FactPreview>(base(projectId) + "/facts/preview", { method: "POST", body: JSON.stringify({
    output_id: outputId, mapping_ids: mappingIds, expected_revision: revision,
  }) });
export const applyReportFacts = (projectId: string, outputId: string, mappingIds: string[], revision: number, previewSha: string) =>
  requestJson<ReportAuthoringState>(base(projectId) + "/facts/apply", { method: "POST", body: JSON.stringify({
    output_id: outputId, mapping_ids: mappingIds, expected_revision: revision, preview_sha256: previewSha,
  }) });

export type ReportTable = { file_name: string; sheet_names: string[]; sheet_name: string; rows: (string | number | boolean | null)[][] };
export type ResultImportRequest = {
  expected_revision: number; source_id: string; kind: "temperature" | "cr" | "mechanical" | "mechanical_qualitative" | 'electrical' | 'resistance_stages' | 'external_reference' | 'linked_temperature';
  sheet_name: string; start_row: number; end_row: number; columns: Record<string, number>;
  sample_ids?: string[];
  unit: "mV" | "V" | "N"; quantity: "absolute" | "delta"; test_type: "mating" | "unmating" | "retention";
  measurement_kind: "peak" | "hold"; group_id: string; row_id: string; step_token: string;
  outcome: "pending" | "pass" | "fail" | "not_applicable"; acceptance_reason: string;
  temperature_selection?: { header_row: number; start_row: number; end_row: number; ambient_column: number;
    current_column: number; temperature_columns: number[]; thermocouples_per_sample: number; sample_count: number };
  zero_intercept: boolean; acknowledge_warnings: boolean; preview_sha256?: string;
};
export type ReportResult = {
  result_id?: string; kind: ResultImportRequest["kind"]; source_id: string; source_sha256: string;
  matrix_id: string; target: ReportMatrixStep; profile: ResultImportRequest; outcome: string; acceptance_reason: string;
  preview_sha256: string; data: { sheet_name: string; unit: string; quantity: string;
    force_field?: string; withdraw_magnitude?: boolean;
    raw_curves?: string[];
    tables?: { title: string; row_heading?: string; column_heading?: string; columns: string[];
      samples: string[]; results: string[][]; curves?: string[]; diagonal?: boolean }[];
    rows?: Record<string, string | number | boolean | null | Record<string, string>>[];
    missing?: boolean; selection_confirmed?: boolean; sample_ids?:string[];
    adoption?: ResultAdoption; excerpt?: string; frozen_chart_count?: number;
    summary?: { min: string; max: string; average: string; stdev: string | null };
    analysis?: { points: { source_row: number | null; current: number; rises: number[]; maximum: number; average: number }[] };
  };
};
export type ReportToolsPackage = {
  project_hint?: string;
  entries: { entry_id: string; label: string; kind: string; supported_for_report: boolean; reason: string;
    source_names: string[]; sample_count?: number | null; sample_ids?: string[] }[];
};
export type ToolsPackageImportRequest = Pick<ResultImportRequest,
  'expected_revision' | 'source_id' | 'kind' | 'group_id' | 'row_id' | 'step_token' | 'outcome' | 'acceptance_reason' | 'preview_sha256'> & {
  package_entry_id: string; sample_ids?: string[]; source_project_confirmed?: boolean;
};
export type SemanticRecord = { stage: string; cells: Record<string, string>; unit: string;
  measurement?: 'ir' | 'dwv'; quantity?: 'absolute' | 'delta' | 'delta_from_absolute';
  voltage_v?: string; duration_s?: string; condition_locator?: string };
export type SemanticResultImportRequest = Pick<ResultImportRequest,
  'expected_revision' | 'source_id' | 'kind' | 'group_id' | 'row_id' | 'step_token' | 'outcome' | 'acceptance_reason' | 'preview_sha256'> & {
  sheet_name: string; semantic_selection: { type: 'electrical' | 'resistance_stages'; records: SemanticRecord[]; selection_confirmed: boolean };
};
export type ResultAdoption = { report_identity: string; source_version: string; source_locator: string; adopted_scope: string;
  applicability_reason: string; adverse_observations: string; source_observations: string;
  confirmed: boolean; customer_reference_allowed: boolean };
export type RelatedResultImportRequest = Pick<ResultImportRequest,
  'expected_revision' | 'source_id' | 'kind' | 'group_id' | 'row_id' | 'step_token' | 'outcome' | 'acceptance_reason' | 'preview_sha256'> & {
  adoption: ResultAdoption; linked_region?: { start: number; end: number; freeze_external_charts: boolean };
};
export type ReportSourceBlock = { index: number; kind: string; text: string; tables: number; charts: number };
export const getReportSourceRegion = (projectId: string, sourceId: string) =>
  requestJson<ReportSourceBlock[]>(base(projectId) + `/sources/${encodeURIComponent(sourceId)}/region`);
export const getReportToolsPackage = (projectId: string, sourceId: string) =>
  requestJson<ReportToolsPackage>(base(projectId) + `/sources/${encodeURIComponent(sourceId)}/package`);
export const getReportSourceTable = (projectId: string, sourceId: string, sheetName = "") =>
  requestJson<ReportTable>(base(projectId) + `/sources/${encodeURIComponent(sourceId)}/table?sheet_name=${encodeURIComponent(sheetName)}`);
export const previewReportResult = (projectId: string, request: ResultImportRequest | ToolsPackageImportRequest | SemanticResultImportRequest | RelatedResultImportRequest) =>
  previewWhenReady(()=>requestJson<ReportResult>(base(projectId) + "/results/preview", { method: "POST", body: JSON.stringify(request) }));
export const confirmReportResult = (projectId: string, request: ResultImportRequest | ToolsPackageImportRequest | SemanticResultImportRequest | RelatedResultImportRequest) =>
  requestJson<ReportAuthoringState>(base(projectId) + "/results/confirm", { method: "POST", body: JSON.stringify(request) })
    .then(state=>{resultChanged(projectId); return state;});

export type ResultTargets = { output_sha256: string; result_id: string;
  result_rows: { table_index: number; row_index: number; step: string; test_item: string }[];
  appendix_tables: { table_index: number; title: string; headers: string[] }[];
  evidence_blocks?: { block_index: number; kind: string; text: string; drawing_count: number; temperature_evidence: boolean; protected_other_step: boolean; owned_current_result: boolean }[];
  unreconciled_temperature_evidence?: boolean };
export const getReportResultTargets = (projectId: string, outputId: string, resultId: string, revision: number) =>
  requestJson<ResultTargets>(base(projectId) + `/outputs/${encodeURIComponent(outputId)}/result-targets/${encodeURIComponent(resultId)}?expected_revision=${revision}`);
export const applyReportResult = (projectId: string, request: { expected_revision: number; output_id: string; output_sha256: string;
  result_id: string; result_table: number; result_row: number; appendix_table: number | null; appendix_title: string;
  evidence_start?: number | null; evidence_end?: number | null; evidence_selection_confirmed?: boolean }) =>
  requestJson<ReportAuthoringState>(base(projectId) + '/results/apply', { method: 'POST', body: JSON.stringify(request) });

export type ReportPhotoSlot = { slot_id: string; caption: string; width_emu: number; height_emu: number;
  media_sha256: string | null; supported: boolean; reason: string | null; rotation: number; flip_horizontal: boolean; flip_vertical: boolean };
export const getReportPhotoSlots = (projectId: string, outputId: string, revision: number) =>
  requestJson<{ output_sha256: string; slots: ReportPhotoSlot[] }>(base(projectId) + `/outputs/${encodeURIComponent(outputId)}/photos?expected_revision=${revision}`);
export type SampleRowLink = {row: number; part: string};
export type SamplePhotoTarget = {
  sample_rows?: SampleRowLink[]; links_changed?: boolean;
  id: string; kind: 'placeholder' | 'existing' | 'insert'; label: string;
  editable: boolean; reason?: string; slot_id?: string;
};
export type SampleChapter = ReportChapter & {
  sample_photos?: SamplePhotoTarget[];
  sample_reference_warning?: string;
  photo_plan?: PhotoPlan;
  photo_plan_warning?: string;
};
export type SamplePhotoDraft = {
  sample_rows?: SampleRowLink[];
  target_id: string; photo: File | ReportSource; caption?: string; group_caption?: string;
};

export function sampleForm(expected_revision: number, chapter_id: string, edits: ChapterEdit[],
  drafts: SamplePhotoDraft[], plan?: PhotoPlan) {
  const body = new FormData();
  if (plan && drafts.length) throw new Error('Choose one set of sample photos.');
  let index = 0;
  const photos = drafts.map(({target_id, photo, caption, group_caption, sample_rows}) => {
    const details = { target_id, sample_rows: sample_rows?.length ? sample_rows : undefined, caption: caption?.trim() || undefined, group_caption: group_caption?.trim() || undefined };
    if ('source_id' in photo) return { ...details, source_id: photo.source_id };
    body.append('files', photo);
    return { ...details, file_index: index++ };
  });
  body.set('request', JSON.stringify({expected_revision, chapter_id, edits, photos,
    photo_plan: plan && appendPhotoPlan(body, plan)}));
  return body;
}

export function saveSampleChapter(projectId: string, outputId: string, revision: number,
  chapter: string, edits: ChapterEdit[], drafts: SamplePhotoDraft[], plan?: PhotoPlan) {
  return requestJson<ReportAuthoringState>(base(projectId) + '/outputs/' + encodeURIComponent(outputId) + '/chapters/samples',
    {method: 'POST', body:sampleForm(revision, chapter, edits, drafts, plan)});
}

export function groupPhotoForm(expected_revision:number, chapter_id:string, matrix_id:string, group_id:string, plan:PhotoPlan) {
  const body = new FormData();
  body.set('request', JSON.stringify({expected_revision,chapter_id,edits:[],matrix_id,group_id,
    photo_plan:appendPhotoPlan(body,plan)}));
  return body;
}

export function saveGroupPhotos(projectId:string, outputId:string, expected_revision:number, chapter_id:string,
  matrix_id:string, group_id:string, plan:PhotoPlan) {
  const body = groupPhotoForm(expected_revision,chapter_id,matrix_id,group_id,plan);
  return requestJson<ReportAuthoringState>(base(projectId) + '/outputs/' + encodeURIComponent(outputId) + '/chapters/group-photos',
    {method:'POST',body});
}

export function previewSampleChapter(projectId: string, outputId: string, revision: number,
  chapter: string, edits: ChapterEdit[], drafts: SamplePhotoDraft[], plan?: PhotoPlan) {
  return requestBlobResponse(base(projectId) + '/outputs/' + encodeURIComponent(outputId) + '/chapters/sample-preview',
    {method: 'POST', body:sampleForm(revision, chapter, edits, drafts, plan)});
}

export function getReportPhotoImage(projectId:string, outputId:string, slotId:string,
  options?:{thumbnail?:boolean; signal?:AbortSignal}) {
  const url=base(projectId) + `/outputs/${encodeURIComponent(outputId)}/photos/${encodeURIComponent(slotId)}`;
  return options?.thumbnail ? requestBlobResponse(url+'?thumbnail=true',{signal:options.signal}) : requestBlobResponse(url);
}
export const applyReportPhotos = (projectId: string, request: { expected_revision: number; output_id: string; output_sha256: string;
  assignments: { slot_id: string; source_id: string; crop_mode: 'preserve' | 'centre_crop'; accept_slot_transform: boolean }[] }) =>
  requestJson<ReportAuthoringState>(base(projectId) + '/photos/apply', { method: 'POST', body: JSON.stringify(request) });

export type CustomerReportIssue = { code: string; location: string; message: string; sha256: string | null };
export type CustomerReportOutput = ReportAuthoringOutput & { review_notices?: string[]; audit?: { passed: boolean; issues: CustomerReportIssue[];
  sensitive_terms: string[]; forbidden_project_ids: string[]; reviewed_parts: Record<string, string>; disclosure_scope_confirmed: boolean; content_review_sha256?: string | null } };
export const generateCustomerReviewCopy = (projectId: string, request: { replace_customer_sha256?:string; customer_destination_token?:string; select_samples?:boolean; archive_previous?:boolean;
  expected_revision: number; output_id: string;
  output_sha256: string; temperature_result_ids: string[]; customer_decisions?: Record<string, string> }) => requestJson<ReportAuthoringState>(base(projectId) + '/customer/generate', { method: 'POST', body: JSON.stringify(request) });
export const checkCustomerReviewCopy = (projectId: string, request: { expected_revision: number; output_id: string;
  output_sha256: string; sensitive_terms: string[]; forbidden_project_ids: string[]; reviewed_parts: Record<string, string>;
  disclosure_scope_confirmed: boolean; content_review_sha256?: string | null }) => requestJson<ReportAuthoringState>(base(projectId) + '/customer/check', { method: 'POST', body: JSON.stringify(request) });
export const downloadCustomerPart = (projectId: string, outputId: string, part: string) =>
  requestBlobResponse(base(projectId) + `/customer/${encodeURIComponent(outputId)}/part?part=${encodeURIComponent(part)}`);
