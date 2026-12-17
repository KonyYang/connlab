export type StepLink = { projectId: string; matrix: string; group: string; row: string; token: string };

const identityKeys = ['matrix','group','row','step'];

export function hasStepIdentity(search:string) {
  const params = new URLSearchParams(search);
  return identityKeys.some(key => params.has(key));
}

export function readStepLink(projectId: string, search: string): StepLink | null {
  const params = new URLSearchParams(search);
  const matrix = params.get('matrix'), group = params.get('group'), row = params.get('row'), token = params.get('step');
  if (identityKeys.some(key => params.getAll(key).length !== 1 || !params.get(key)?.trim())) return null;
  return matrix && group && row && token ? { projectId, matrix, group, row, token } : null;
}

export function stepQuery(step: StepLink) {
  return new URLSearchParams({matrix: step.matrix, group: step.group, row: step.row, step: step.token});
}

export function isResultsRoute(search: string) {
  const params = new URLSearchParams(search);
  return params.get('chapter') === '6' || params.get('worksheet') === '6' || hasStepIdentity(search);
}
