import { useLayoutEffect, useRef } from 'react';

export function useReportChapterViewport(chapterId: string | undefined) {
  const ref = useRef<HTMLElement>(null);

  useLayoutEffect(() => {
    const region = ref.current;
    if (!chapterId || !region) return;
    const tables = '.sg-scroll, .report-equipment-scroll';

    function alignTableHeadings() {
      if (!region) return;
      const top = region.getBoundingClientRect().top + region.clientTop;
      // The inner containers scroll horizontally. Align their sticky headings to the chapter's vertical viewport.
      for (const table of region.querySelectorAll<HTMLElement>(tables)) {
        const offset = Math.max(0, top - table.getBoundingClientRect().top - table.clientTop);
        table.style.setProperty('--report-table-heading-offset', offset + 'px');
      }
    }

    function onHistoryToggle(event: Event) {
      const details = event.target;
      if (!region || !(details instanceof HTMLDetailsElement) || !details.matches('.report-chapter-history > details')) return;
      // The summary stays visible while reading history. Return to it when its content is folded.
      if (!details.open) region.scrollTop = 0;
      alignTableHeadings();
    }

    region.scrollTop = 0;
    alignTableHeadings();
    region.addEventListener('scroll', alignTableHeadings, { passive: true });
    region.addEventListener('toggle', onHistoryToggle, true);

    // Equipment and sample content can arrive after the chapter becomes visible.
    const content = new MutationObserver(alignTableHeadings);
    content.observe(region, { childList: true, subtree: true });
    const resize = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(alignTableHeadings);
    resize?.observe(region);

    return () => {
      region.removeEventListener('scroll', alignTableHeadings);
      region.removeEventListener('toggle', onHistoryToggle, true);
      content.disconnect();
      resize?.disconnect();
    };
  }, [chapterId]);

  return ref;
}
