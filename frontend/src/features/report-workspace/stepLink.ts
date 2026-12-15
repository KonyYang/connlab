export type StepLink = { projectId: string; matrix: string; group: string; row: string; token: string };

export function readStepLink(projectId: string, search: string): StepLink | null {
  const params = new URLSearchParams(search);
  const matrix = params.get('matrix'), group = params.get('group'), row = params.get('row'), token = params.get('step');
  return matrix && group && row && token ? { projectId, matrix, group, row, token } : null;
}

export function stepQuery(step: StepLink) {
  return new URLSearchParams({matrix: step.matrix, group: step.group, row: step.row, step: step.token});
}
