import {useLayoutEffect, useRef} from 'react';

const warning = 'Leave this report and discard unsaved changes?';

export function useReportLeaveGuard(unsaved:boolean, projectVisit?:string, unresolved=false) {
  const leaving = useRef(false);
  useLayoutEffect(() => {
    if (!unsaved) return;
    const unload = (event:BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    // A report visit and a step link share a pathname. Only a URL
    // change can remove the mounted editor. Saving focus with replaceState is safe.
    const address = () => location.pathname + location.search;
    const origin = address();
    const path = projectVisit && '/projects/'+encodeURIComponent(projectVisit);
    const safe = (next:URL) => next.origin===location.origin && !!path &&
      (next.pathname===path || next.pathname===path+'/report-workspace');
    const allow = () => {
      if (!unresolved) return window.confirm(warning);
      window.alert('Check the save receipt before leaving this project.');
      return false;
    };
    const entry = history.state;
    const navigation = (window as Window & {navigation?:EventTarget}).navigation;
    const navigate = (event:Event) => {
      const destination = (event as Event & {destination?:{sameDocument:boolean;url:string}}).destination;
      if (!event.cancelable || leaving.current || !destination?.sameDocument) return;
      const next = new URL(destination.url);
      if (!safe(next) && next.pathname + next.search !== origin && !allow()) event.preventDefault();
    };
    // Older WebViews can only guard same-document Back at popstate. Intercept
    // before the router drops the form and restore the original entry on Cancel.
    const pop = (event:PopStateEvent) => {
      if (leaving.current || safe(new URL(location.href)) || address() === origin || allow()) return;
      history.pushState(entry, '', origin);
      event.stopImmediatePropagation();
    };
    window.addEventListener('beforeunload',unload);
    if (!navigation) window.addEventListener('popstate',pop,true);
    navigation?.addEventListener('navigate',navigate);
    return () => {
      window.removeEventListener('beforeunload',unload);
      if (!navigation) window.removeEventListener('popstate',pop,true);
      navigation?.removeEventListener('navigate',navigate);
    };
  },[unsaved,projectVisit,unresolved]);
  return (back:()=>void) => {
    if (unsaved && !projectVisit && (unresolved || !window.confirm(warning))) return;
    leaving.current = true;
    try { back(); } finally { leaving.current = false; }
  };
}
