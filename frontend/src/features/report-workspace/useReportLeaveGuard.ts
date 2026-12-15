import {useLayoutEffect, useRef} from 'react';

const warning = 'Leave this report and discard unsaved changes?';

export function useReportLeaveGuard(unsaved:boolean) {
  const leaving = useRef(false);
  useLayoutEffect(() => {
    if (!unsaved) return;
    const unload = (event:BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    // The full editor and standalone worksheet share a pathname. Only a URL
    // change can remove the mounted editor. Saving focus with replaceState is safe.
    const address = () => location.pathname + location.search;
    const origin = address();
    const entry = history.state;
    const navigation = (window as Window & {navigation?:EventTarget}).navigation;
    const navigate = (event:Event) => {
      const destination = (event as Event & {destination?:{sameDocument:boolean;url:string}}).destination;
      if (!event.cancelable || leaving.current || !destination?.sameDocument) return;
      const next = new URL(destination.url);
      if (next.pathname + next.search !== origin && !window.confirm(warning)) event.preventDefault();
    };
    // Older WebViews can only guard same-document Back at popstate. Intercept
    // before the router drops the form and restore the original entry on Cancel.
    const pop = (event:PopStateEvent) => {
      if (leaving.current || address() === origin || window.confirm(warning)) return;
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
  },[unsaved]);
  return (back:()=>void) => {
    if (unsaved && !window.confirm(warning)) return;
    leaving.current = true;
    try { back(); } finally { leaving.current = false; }
  };
}
