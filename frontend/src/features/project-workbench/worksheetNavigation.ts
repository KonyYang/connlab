import {createContext} from 'react';
import type {StepLink} from '../report-workspace/stepLink';
import {getRuntimeEnvironment, storageNamespace} from '../../runtimeEnvironment';

export const LaunchWorksheet = createContext<((step: StepLink) => void) | null>(null);

type Position = {
  step: StepLink;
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

export function rememberPosition(step: StepLink, button: HTMLElement) {
  const position: Position = {
    step, scroll: containers(button).map(node => [node.scrollLeft, node.scrollTop]),
    windowX: window.scrollX, windowY: window.scrollY,
  };
  history.replaceState({...history.state, worksheetOrigin: position,
    connlabRuntimeScope: storageNamespace('history')}, '');
}

export function returnPosition(projectId: string): Position | undefined {
  const data = history.state?.worksheetOrigin;
  if (data?.step?.projectId === projectId && getRuntimeEnvironment() &&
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
  const frame = requestAnimationFrame(() => { if (document.activeElement === button) restore(); });
  return () => cancelAnimationFrame(frame);
}
