import { useLayoutEffect, useRef } from 'react';

export function useReportChapterViewport(chapterId: string | undefined) {
  const ref = useRef<HTMLElement>(null);

  useLayoutEffect(() => {
    const region = ref.current;
    if (!chapterId || !region) return;
    const tables = '.sg-scroll, .report-equipment-scroll';
    const equipmentHeightProperty = '--report-equipment-table-max-height';
    const minimumEquipmentViewport = 128;
    const viewport = region;
    let pendingLayout: number | undefined;

    function alignTableHeadings() {
      const top = viewport.getBoundingClientRect().top + viewport.clientTop;
      // The inner containers scroll horizontally. Align their sticky headings to the chapter's vertical viewport.
      for (const table of viewport.querySelectorAll<HTMLElement>(tables)) {
        const offset = Math.max(0, top - table.getBoundingClientRect().top - table.clientTop);
        table.style.setProperty('--report-table-heading-offset', offset + 'px');
      }
    }

    function layout() {
      pendingLayout = undefined;
      const equipment = viewport.querySelector<HTMLElement>('.report-equipment-scroll');
      if (equipment && viewport.clientHeight) {
        const ending = Math.max(...Array.from(viewport.children, child => child.getBoundingClientRect().bottom));
        const padding = parseFloat(getComputedStyle(viewport).paddingBlockEnd);
        const contentHeight = ending - viewport.getBoundingClientRect().top - viewport.clientTop
          + viewport.scrollTop + padding;
        const available = Math.floor(viewport.clientHeight - contentHeight + equipment.getBoundingClientRect().height);
        const fullHeight = equipment.scrollHeight + equipment.offsetHeight - equipment.clientHeight;
        // If expanded chapter content leaves too little room for the table, scroll the chapter as a whole.
        if (available >= Math.min(minimumEquipmentViewport, fullHeight)) {
          viewport.style.setProperty(equipmentHeightProperty, available + 'px');
        } else {
          viewport.style.removeProperty(equipmentHeightProperty);
        }
      }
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
      viewport.style.removeProperty(equipmentHeightProperty);
      if (pendingLayout !== undefined) cancelAnimationFrame(pendingLayout);
      content.disconnect();
      resize?.disconnect();
    };
  }, [chapterId]);

  return ref;
}
