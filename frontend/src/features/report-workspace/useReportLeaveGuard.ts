import {useEffect, useRef} from 'react';

const warning = 'Leave this report and discard unsaved changes?';

export function useReportLeaveGuard(unsaved:boolean) {
  const leaving = useRef(false);
  useEffect(() => {
    if (!unsaved) return;
    const unload = (event:BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    // In-app navigation does not fire beforeunload. Chromium exposes cancellable
    // same-document navigations, including sidebar links and browser history.
    const navigation = (window as Window & {navigation?:EventTarget}).navigation;
    const navigate = (event:Event) => {
      const destination = (event as Event & {destination?:{sameDocument:boolean;url:string}}).destination;
      if (!event.cancelable || leaving.current || !destination?.sameDocument) return;
      if (new URL(destination.url).pathname !== location.pathname && !window.confirm(warning)) event.preventDefault();
    };
    window.addEventListener('beforeunload',unload);
    navigation?.addEventListener('navigate',navigate);
    return () => {
      window.removeEventListener('beforeunload',unload);
      navigation?.removeEventListener('navigate',navigate);
    };
  },[unsaved]);
  return (back:()=>void) => {
    if (unsaved && !window.confirm(warning)) return;
    leaving.current = true;
    try { back(); } finally { leaving.current = false; }
  };
}
