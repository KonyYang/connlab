import { requestJson } from './client';

export type PurposeDraft = { revision: number; text: string; template_id: string | null; confirmed_fields?: Record<string, string>;
  origin?:'blank'|'manual'|'cleared' };
export type PurposeSource = { text: string; source_name: string; source_sha256: string };
export type PurposeTemplate = PurposeSource & { id: string; name: string };

const templatesPath = '/api/report-templates/purpose';

function projectPath(projectId: string) {
  return `/api/projects/${encodeURIComponent(projectId)}/report-workspace/purpose`;
}

export function getPurposeDraft(projectId: string) {
  return requestJson<PurposeDraft>(projectPath(projectId));
}

export function savePurposeDraft(projectId: string, input: { expected_revision: number; text: string; template_id: string | null }) {
  return requestJson<PurposeDraft>(projectPath(projectId), { method: 'PUT', body: JSON.stringify(input) });
}

export function getPurposeTemplates() {
  return requestJson<{ templates: PurposeTemplate[] }>(templatesPath);
}

export function inspectPurposeTemplate(file: File) {
  const body = new FormData();
  body.append('file', file);
  return requestJson<PurposeSource>(`${templatesPath}/inspect`, { method: 'POST', body });
}

export function createPurposeTemplate(input: PurposeSource & { name: string }) {
  return requestJson<PurposeTemplate>(templatesPath, { method: 'POST', body: JSON.stringify(input) });
}
