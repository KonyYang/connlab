export type StepLink = { projectId: string; matrix: string; group: string; row: string; token: string; basis?:boolean; retest?:string; panel?:"details"|"sources" };

const identityKeys = ['matrix','group','row','step'];

export function hasStepIdentity(search:string) {
  const params = new URLSearchParams(search);
  return identityKeys.some(key => params.has(key));
}

export function readStepLink(projectId: string, search: string): StepLink | null {
  const params = new URLSearchParams(search);
  const matrix = params.get('matrix'), group = params.get('group'), row = params.get('row'), token = params.get('step');
  if (identityKeys.some(key => params.getAll(key).length !== 1 || !params.get(key)?.trim())) return null;
  const basis=params.get('basis'), retest=params.get('retest'), panel=params.get('panel');
  if (panel!==null && (params.getAll('panel').length!==1 || (panel!=='details' && panel!=='sources'))) return null;
  if (basis!==null && (basis!=='review' || params.getAll('basis').length!==1)) return null;
  if (retest!==null && (!basis || !retest.trim() || params.getAll('retest').length!==1)) return null;
  return matrix && group && row && token
    ? {projectId,matrix,group,row,token,...(basis?{basis:true}:{}),...(retest?{retest}:{}),...(panel?{panel}:{})} : null;
}

export function stepQuery(step: StepLink) {
  const params=new URLSearchParams({matrix: step.matrix, group: step.group, row: step.row, step: step.token});
  if (step.panel) params.set('panel',step.panel);
  if (step.basis) params.set('basis','review');
  if (step.basis && step.retest) params.set('retest',step.retest);
  return params;
}

// A verified move must survive F5 without replacing a different navigation or review target.
export function followStepLink(origin: StepLink|null, next: StepLink) {
  if (!origin || origin.projectId!==next.projectId || origin.matrix!==next.matrix) return;
  const url=new URL(window.location.href);
  const link=readStepLink(next.projectId,url.search);
  if (!link || link.basis || link.matrix!==origin.matrix || link.group!==origin.group ||
      link.row!==origin.row || link.token!==origin.token) return;
  url.searchParams.delete('panel');
  stepQuery(next).forEach((value,key)=>url.searchParams.set(key,value));
  try { window.history.replaceState(window.history.state,'',url); }
  catch { /* A restricted webview can still reopen the saved step in this sheet. */ }
}

export function isResultsRoute(search: string) {
  const params = new URLSearchParams(search);
  return params.get('chapter') === '6' || params.get('worksheet') === '6' || hasStepIdentity(search);
}
