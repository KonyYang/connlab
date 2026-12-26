import {createContext, type RefObject} from 'react';
import type {MatrixView} from "./matrixProgress";
import type {StepLink} from '../report-workspace/stepLink';
import {getRuntimeEnvironment, storageNamespace} from '../../runtimeEnvironment';

export const LaunchWorksheet = createContext<((step: StepLink) => void) | null>(null);

// Capture a view at departure, not on each keystroke or scroll event. The
// general Report entry has no step and must not pin an earlier step by accident.
export const CaptureMatrixView = createContext<RefObject<(() => void) | null> | null>(null);

type Origin = {step:StepLink; projectId?:never; matrix?:never} | {step?:never; projectId:string; matrix:string};
type Position = Origin & {
  view?: MatrixView;
  scroll: [number, number][];
  windowX: number;
  windowY: number;
};

// A history entry belongs to one visit. It also retains its original URL/query filters.
// Keep nested table scroll separate from the app shell and the browser viewport.
function containers(button: HTMLElement) {
  const parents: HTMLElement[] = [];
  for (let node = button.parentElement; node; node = node.parentElement) {
    if (/(auto|scroll)/.test(getComputedStyle(node).overflowX + getComputedStyle(node).overflowY)) {
      parents.push(node);
    }
  }
  return parents;
}

export function rememberPosition(origin:Origin, anchor:HTMLElement, view:MatrixView) {
  const position: Position = {
    ...origin, view, scroll: containers(anchor).map(node => [node.scrollLeft, node.scrollTop]),
    windowX: window.scrollX, windowY: window.scrollY,
  };
  history.replaceState({...history.state, worksheetOrigin: position,
    connlabRuntimeScope: storageNamespace('history')}, '');
}

export function returnPosition(projectId: string): Position | undefined {
  const data = history.state?.worksheetOrigin;
  if ((data?.step?.projectId ?? data?.projectId) === projectId && Array.isArray(data.scroll) && getRuntimeEnvironment() &&
      history.state.connlabRuntimeScope === storageNamespace('history')) return data;
}

export function revealMatch(table:HTMLTableElement, keepVisible=false) {
  const wrap=table.parentElement;
  const first=table.querySelector<HTMLElement>('button.runtime-console-matrix-token');
  if (!wrap || !first) return;
  const box=wrap.getBoundingClientRect();
  const corner=table.querySelector('th')?.getBoundingClientRect();
  const left=corner?.right ?? box.left;
  const top=corner?.bottom ?? box.top;
  if (keepVisible && Array.from(table.querySelectorAll('button.runtime-console-matrix-token')).some(item=>{
    const rect=item.getBoundingClientRect();
    return rect.left>=left && rect.right<=box.right && rect.top>=top && rect.bottom<=box.bottom;
  })) return;
  // Bring the whole group column into view where possible, including
  // sibling steps sharing the first matching row.
  const cell=first.getBoundingClientRect();
  const group=first.closest('td')?.getBoundingClientRect();
  const span=group && group.width+8<=box.right-left ? group : cell;
  if (span.right>box.right) wrap.scrollLeft+=span.right-box.right+4;
  else if (span.left<left) wrap.scrollLeft-=left-span.left+4;
  if (cell.bottom>box.bottom) wrap.scrollTop+=cell.bottom-box.bottom+8;
  else if (cell.top<top) wrap.scrollTop-=top-cell.top+8;
}

export function restorePosition(position: Position, anchor: HTMLElement) {
  const button = position.step ? anchor : anchor.parentElement;
  if (!button) return;
  button.focus({preventScroll: true});
  const nodes = containers(anchor);
  const restore = () => {
    nodes.forEach((node,index) => {
      const offset = position.scroll[index];
      if (offset) [node.scrollLeft, node.scrollTop] = offset;
    });
    if (window.scrollX !== position.windowX || window.scrollY !== position.windowY) {
      window.scrollTo(position.windowX, position.windowY);
    }
  };
  restore();
  // The shell and the Group controls can settle one paint after the tokens.
  const frame = requestAnimationFrame(() => {
    if (document.activeElement !== button) return;
    restore();
    if (!position.step) {
      if (anchor instanceof HTMLTableElement && (position.view?.search || position.view?.filter!=="all")) revealMatch(anchor,true);
      return;
    }
    // Filters, wrapped labels or a resized viewport can change the row offsets.
    // Preserve the exact scroll whenever the original token remains reachable.
    const rect = button.getBoundingClientRect();
    const x = rect.left + rect.width/2, y = rect.top + rect.height/2;
    if (rect.width && rect.height && !button.contains(document.elementFromPoint(x,y))) {
      button.scrollIntoView({block:"center",inline:"center"});
    }
  });
  return () => cancelAnimationFrame(frame);
}
