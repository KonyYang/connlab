export type StepLink = { projectId: string; matrix: string; group: string; row: string; token: string; basis?:boolean; retest?:string };

const identityKeys = ['matrix','group','row','step'];

export function hasStepIdentity(search:string) {
  const params = new URLSearchParams(search);
  return identityKeys.some(key => params.has(key));
}

export function readStepLink(projectId: string, search: string): StepLink | null {
  const params = new URLSearchParams(search);
  const matrix = params.get('matrix'), group = params.get('group'), row = params.get('row'), token = params.get('step');
  if (identityKeys.some(key => params.getAll(key).length !== 1 || !params.get(key)?.trim())) return null;
  const basis=params.get('basis'), retest=params.get('retest');
  if (basis!==null && (basis!=='review' || params.getAll('basis').length!==1)) return null;
  if (retest!==null && (!basis || !retest.trim() || params.getAll('retest').length!==1)) return null;
  return matrix && group && row && token
    ? {projectId,matrix,group,row,token,...(basis?{basis:true}:{}),...(retest?{retest}:{})} : null;
}

export function stepQuery(step: StepLink) {
  const params=new URLSearchParams({matrix: step.matrix, group: step.group, row: step.row, step: step.token});
  if (step.basis) params.set('basis','review');
  if (step.basis && step.retest) params.set('retest',step.retest);
  return params;
}

export function isResultsRoute(search: string) {
  const params = new URLSearchParams(search);
  return params.get('chapter') === '6' || params.get('worksheet') === '6' || hasStepIdentity(search);
}
