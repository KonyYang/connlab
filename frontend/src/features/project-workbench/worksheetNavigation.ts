import {createContext} from 'react';
import type {MatrixView} from "./matrixProgress";
import type {StepLink} from '../report-workspace/stepLink';
import {getRuntimeEnvironment, storageNamespace} from '../../runtimeEnvironment';

export const LaunchWorksheet = createContext<((step: StepLink, destination?: "report") => void) | null>(null);

type Position = {
  step: StepLink;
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

export function rememberPosition(step: StepLink, button: HTMLElement, view?: MatrixView) {
  const position: Position = {
    step, view, scroll: containers(button).map(node => [node.scrollLeft, node.scrollTop]),
    windowX: window.scrollX, windowY: window.scrollY,
  };
  history.replaceState({...history.state, worksheetOrigin: position,
    connlabRuntimeScope: storageNamespace('history')}, '');
}

export function returnPosition(projectId: string): Position | undefined {
  const data = history.state?.worksheetOrigin;
  if (data?.step?.projectId === projectId && Array.isArray(data.scroll) && getRuntimeEnvironment() &&
      history.state.connlabRuntimeScope === storageNamespace('history')) return data;
}

export function restorePosition(position: Position, button: HTMLElement) {
  button.focus({preventScroll: true});
  const nodes = containers(button);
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
