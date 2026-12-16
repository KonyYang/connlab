import { createContext, useContext, useLayoutEffect, type RefObject } from "react";

export const GroupEditGuard = createContext<RefObject<(() => boolean) | null> | null>(null);

// Group notes are saved explicitly. Keep the Workbench mounted during a save
// or while any group still has a local edit, including on browser Back.
export function useGroupEditGuard(isBlocked: () => boolean) {
  const guard = useContext(GroupEditGuard);
  useLayoutEffect(() => {
    if (guard) guard.current = isBlocked;
    const origin = location.pathname + location.search;
    const state = history.state;
    const unload = (event:BeforeUnloadEvent) => {
      if (isBlocked()) { event.preventDefault(); event.returnValue = ""; }
    };
    const navigation = (window as Window & {navigation?:EventTarget}).navigation;
    const navigate = (event:Event) => {
      const destination = (event as Event & {destination?:{sameDocument:boolean;url:string}}).destination;
      if (!event.cancelable || !destination?.sameDocument) return;
      const next = new URL(destination.url);
      if (next.pathname + next.search !== origin && isBlocked()) event.preventDefault();
    };
    const pop = (event:PopStateEvent) => {
      if (location.pathname + location.search === origin || !isBlocked()) return;
      history.pushState(state,"",origin);
      event.stopImmediatePropagation();
    };
    navigation?.addEventListener("navigate",navigate);
    window.addEventListener("beforeunload",unload);
    window.addEventListener("popstate",pop,true);
    return () => {
      if (guard?.current === isBlocked) guard.current = null;
      navigation?.removeEventListener("navigate",navigate);
      window.removeEventListener("beforeunload",unload);
      window.removeEventListener("popstate",pop,true);
    };
  },[guard,isBlocked]);
}
