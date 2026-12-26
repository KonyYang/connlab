import { useLayoutEffect, useRef } from 'react';

export function useReportChapterViewport(chapterId: string | undefined) {
  const ref = useRef<HTMLElement>(null);

  useLayoutEffect(() => {
    const region = ref.current;
    if (!chapterId || !region) return;
    const scrollableTables = '.report-equipment-scroll, .rt-editor .rt-scroll';
    const tableHeightProperty = '--report-table-max-height';
    const minimumTableViewport = 128;
    const viewport = region;
    let pendingLayout: number | undefined;
    let boundedTable: HTMLElement | undefined;

    function alignTableHeadings() {
      const top = viewport.getBoundingClientRect().top + viewport.clientTop;
      // Horizontal table wrappers also contain sticky headings. Align them to the chapter viewport.
      const controls = viewport.querySelector<HTMLElement>('.c6-label');
      const groupTools = controls && getComputedStyle(controls).position === 'sticky'
        ? controls.getBoundingClientRect() : undefined;
      viewport.style.setProperty('--report-results-controls-height', (groupTools?.height ?? 0) + 'px');
      for (const table of viewport.querySelectorAll<HTMLElement>(
        `.sg-scroll, ${scrollableTables}, .c6-scroll, .c6m-scroll, .c6m-stats, .c6m-readings`
      )) {
        const headingTop = table.classList.contains('c6-grid') ? Math.max(top, groupTools?.bottom ?? top) : top;
        const offset = Math.max(0, headingTop - table.getBoundingClientRect().top - table.clientTop);
        table.style.setProperty('--report-table-heading-offset', offset + 'px');
      }
    }

    function layout() {
      pendingLayout = undefined;
      const tables = Array.from(viewport.querySelectorAll<HTMLElement>(scrollableTables));
      let largest: {element: HTMLElement; height: number} | undefined;
      let hiddenHeight = 0;
      for (const element of tables) {
        const overflow = element.scrollHeight - element.clientHeight;
        hiddenHeight += overflow;
        const height = element.getBoundingClientRect().height + overflow;
        if (!largest || largest.height < height) largest = {element, height};
      }

      let next: HTMLElement | undefined;
      if (largest && viewport.clientHeight) {
        const ending = Math.max(...Array.from(viewport.children, child => child.getBoundingClientRect().bottom));
        const padding = parseFloat(getComputedStyle(viewport).paddingBlockEnd);
        const contentHeight = ending - viewport.getBoundingClientRect().top - viewport.clientTop
          + viewport.scrollTop + padding + hiddenHeight;
        const available = Math.floor(viewport.clientHeight - contentHeight + largest.height);
        // Bound one table only. Expanded material or several long tables can require chapter scrolling.
        if (available < largest.height && available >= Math.min(minimumTableViewport, largest.height)) {
          next = largest.element;
          next.style.setProperty(tableHeightProperty, available + 'px');
        }
      }
      if (boundedTable !== next) boundedTable?.style.removeProperty(tableHeightProperty);
      boundedTable = next;
      alignTableHeadings();
    }

    function scheduleLayout() {
      if (pendingLayout === undefined) pendingLayout = requestAnimationFrame(layout);
    }

    function onDetailsToggle(event: Event) {
      const details = event.target;
      if (!(details instanceof HTMLDetailsElement)) return;
      if (!details.open && details.matches('.report-chapter-history > details')) viewport.scrollTop = 0;
      scheduleLayout();
    }

    const resize = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(scheduleLayout);
    function observeContent() {
      resize?.disconnect();
      resize?.observe(viewport);
      for (const child of viewport.children) resize?.observe(child);
      scheduleLayout();
    }

    viewport.scrollTop = 0;
    observeContent();
    viewport.addEventListener('scroll', alignTableHeadings, { passive: true });
    viewport.addEventListener('toggle', onDetailsToggle, true);
    const content = new MutationObserver(observeContent);
    content.observe(viewport, { childList: true, subtree: true });

    return () => {
      viewport.removeEventListener('scroll', alignTableHeadings);
      viewport.removeEventListener('toggle', onDetailsToggle, true);
      boundedTable?.style.removeProperty(tableHeightProperty);
      viewport.style.removeProperty('--report-results-controls-height');
      if (pendingLayout !== undefined) cancelAnimationFrame(pendingLayout);
      content.disconnect();
      resize?.disconnect();
    };
  }, [chapterId]);

  return ref;
}
