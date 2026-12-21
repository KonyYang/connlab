import { useLayoutEffect, useRef, useState } from 'react';

// Fixed, single-line data rows keep the native scrollbar aligned with original row IDs.
export const SOURCE_ROW_HEIGHT = 24;
const PREVIEW_ROWS = 6;
const OVERSCAN = 8;

export function useSourceRowWindow(startRow: number, total: number, initialScrollTop = 0, initialScrollLeft = 0) {
  const viewport = useRef<HTMLDivElement>(null);
  const header = useRef<HTMLTableSectionElement>(null);
  const [scrollTop, setScrollTop] = useState(initialScrollTop);
  useLayoutEffect(() => {
    const scroller = viewport.current;
    const tableHeader = header.current;
    if (!scroller || !tableHeader) return;
    const measure = () => {
      // Include the header, borders and any horizontal scrollbar in addition to the visible rows.
      const chromeHeight = scroller.offsetHeight - scroller.clientHeight;
      const height = tableHeader.getBoundingClientRect().height + PREVIEW_ROWS * SOURCE_ROW_HEIGHT + chromeHeight;
      scroller.style.maxHeight = `${height}px`;
    };
    measure();
    scroller.scrollTop = initialScrollTop;
    scroller.scrollLeft = initialScrollLeft;
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
    observer?.observe(scroller);
    observer?.observe(tableHeader);
    return () => observer?.disconnect();
  }, []);
  const firstVisible = Math.max(0, Math.min(Math.floor(scrollTop / SOURCE_ROW_HEIGHT), total - PREVIEW_ROWS));
  const first = Math.max(0, firstVisible - OVERSCAN);
  const end = Math.min(total, firstVisible + PREVIEW_ROWS + OVERSCAN);
  return { viewport, header, setScrollTop,
    rows: Array.from({ length: end - first }, (_, index) => startRow + first + index),
    topPadding: first * SOURCE_ROW_HEIGHT, bottomPadding: (total - end) * SOURCE_ROW_HEIGHT };
}
