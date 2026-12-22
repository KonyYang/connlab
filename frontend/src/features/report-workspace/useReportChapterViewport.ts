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

    region.scrollTop = 0;
    alignTableHeadings();
    region.addEventListener('scroll', alignTableHeadings, { passive: true });

    // Equipment and sample content can arrive after the chapter becomes visible.
    const content = new MutationObserver(alignTableHeadings);
    content.observe(region, { childList: true, subtree: true });
    const resize = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(alignTableHeadings);
    resize?.observe(region);

    return () => {
      region.removeEventListener('scroll', alignTableHeadings);
      content.disconnect();
      resize?.disconnect();
    };
  }, [chapterId]);

  return ref;
}
