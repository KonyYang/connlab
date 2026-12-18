import { ApiRequestError, requestJson } from './client';
import type { ReportAuthoringState, DocumentReviewIdentity, ReportMatrixStep } from './reportAuthoring';

export type InterimDeliveryScope = { matrix_id: string; steps: Pick<ReportMatrixStep, 'group_id' | 'row_id' | 'step_token'>[];
  conclusions_checked: boolean };
type DeliveredScope = { kind: 'final' | 'interim'; matrix_id: string; scope_id: string; steps: ReportMatrixStep[] };
export type ReportDeliveryOperation = { operation_id: string; status: string;
  output_id?: string; output_sha256?: string; customer_output_id?: string; customer_sha256?: string; basis_sha256?: string;
  scope?: DeliveredScope | null; revision_id?: string | null; saved_at?: string | null;
  items: { role: string; file_name: string; status: string; download_url?: string; sha256?: string }[]; formal_release?: boolean };
export type ReportConsistency = {
  sha256:string; notices?:string[];
  items:{id:string;chapter:number|null;usage_window?:string[];label:string;current:string;proposed:string;blocking:boolean;reason:string}[];
};
export type ReportDeliveryPreview = { consistency?:ReportConsistency | null; can_save: boolean; issues: { code: string; message: string }[];
  output_id?: string; output_sha256?: string; customer_output_id?: string | null;
  preview_sha256: string | null; review_sha256?: string; expected_revision?: number;
  workspace?: { files: { role: string; file_name: string; destination?: string; replaces_existing: boolean; archive_required: boolean }[]; notice: string } | null;
  scope?: DeliveredScope; revision_id?: string; outside_pending?: ReportMatrixStep[];
  operation: ReportDeliveryOperation | null; operation_matches_current?: boolean };
const base = (id: string) => `/api/projects/${encodeURIComponent(id)}/report-workspace/authoring/delivery`;
export const getReportDelivery = (id: string) => requestJson<ReportDeliveryPreview>(base(id));
export const getReportDeliveryHistory = (id: string) => requestJson<ReportDeliveryOperation[]>(base(id) + '/history');
const postPreview = (id: string, request: DocumentReviewIdentity & {
  customer_output_id?: string; delivery_scope?: InterimDeliveryScope;
}) => requestJson<ReportDeliveryPreview>(base(id) + '/preview', { method: 'POST', body: JSON.stringify(request) });
export const previewInterimDelivery = (id: string, request: DocumentReviewIdentity & {
  customer_output_id?: string; delivery_scope: InterimDeliveryScope;
}) => postPreview(id, request);
export async function previewReportConsistency(id: string, request: DocumentReviewIdentity & {
  delivery_scope?: InterimDeliveryScope;
}) {
  // After recording a reason the server can still be finishing the local
  // project snapshot. Only retry a preview refused before it reached the handler.
  const delays = [100, 250, 500];
  for (let attempt = 0; ; attempt++) {
    try {
      return await postPreview(id, request);
    } catch (error) {
      if (attempt >= delays.length || !(error instanceof ApiRequestError) || error.status !== 409 ||
          !error.detail || typeof error.detail !== 'object' || !('code' in error.detail) ||
          error.detail.code !== 'project_registry_busy') throw error;
      await new Promise(resolve => setTimeout(resolve, delays[attempt]));
    }
  }
}
export const reviewReportConsistency = (id:string,request:DocumentReviewIdentity & {
  customer_output_id?:string; delivery_scope?:InterimDeliveryScope; consistency_sha256:string;
  decisions:{id:string;reason:string}[];
}) => requestJson<ReportAuthoringState>(base(id) + '/consistency-review', {method:'POST',body:JSON.stringify(request)});
export const confirmReportRetainedContent = (id: string, request: DocumentReviewIdentity & {
  review_sha256: string; confirmed_by: string; notes: string;
}) => requestJson<ReportAuthoringState>(base(id) + '/content-review', { method: 'POST', body: JSON.stringify(request) });
export const saveReviewedReports = (id: string, request: DocumentReviewIdentity & {
  customer_output_id: string; delivery_scope?: InterimDeliveryScope; preview_sha256: string; confirmed_by: string;
}) => requestJson<ReportAuthoringState>(base(id) + '/save', { method: 'POST', body: JSON.stringify(request) });
export const resumeReviewedReportSave = (id: string, operationId: string) =>
  requestJson<ReportAuthoringState>(base(id) + '/resume', { method: 'POST', body: JSON.stringify({ operation_id: operationId }) });
