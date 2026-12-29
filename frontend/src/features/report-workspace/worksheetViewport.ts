function lowerEdge(chapter:HTMLElement) {
  const bar=chapter.closest('.report-editor')?.querySelector('.report-save-bar')?.getBoundingClientRect();
  // A collapsed status row has an all-zero rect. Treating its top as an
  // obstruction scrolls the active step above the header on compact screens.
  return Math.min(innerHeight,chapter.getBoundingClientRect().bottom,bar?.height ? bar.top : Infinity);
}

export function fieldVisible(field:HTMLTextAreaElement,chapter?:HTMLElement|null) {
  const rect=field.getBoundingClientRect();
  const visible=(y:number)=>!document.elementFromPoint || field.contains(document.elementFromPoint(rect.left+rect.width/2,y));
  return rect.top>=Math.max(0,chapter?.getBoundingClientRect().top ?? 0) && rect.bottom<=(chapter?lowerEdge(chapter):innerHeight) &&
    visible(rect.top+2) && visible(rect.bottom-2);
}

// A reflow can put the review warning in the other column or under the
// save bar. Keep the whole warning in view when it fits with the step and
// the active editor. Long manual content must not displace the editor.
export function revealWorksheetField(field:HTMLTextAreaElement,chapter?:HTMLElement|null) {
  if (!fieldVisible(field,chapter)) field.scrollIntoView?.({block:'center',inline:'nearest'});
  if (!chapter) return;
  const row=field.closest('tr');
  const step=row?.cells[0];
  if (!row || !step) return;
  const header=row.closest('table')?.querySelector('thead th:last-child');
  const top=Math.max(chapter.getBoundingClientRect().top,header?.getBoundingClientRect().bottom ?? 0)+3;
  const bottom=lowerEdge(chapter)-3;
  const rect=field.getBoundingClientRect();
  const stepRect=step.getBoundingClientRect();
  const stepTop=stepRect.top;
  const warningBottom=Math.max(rect.bottom,...Array.from(row.querySelectorAll('.c6-difference,.c6-verdict'),
    item=>item.getBoundingClientRect().bottom));
  const rowEnd=Math.max(warningBottom,stepRect.bottom,row.cells[row.cells.length-1].getBoundingClientRect().bottom);
  const end=[rowEnd,warningBottom].find(edge=>edge-stepTop<=bottom-top) ?? rect.bottom;
  const start=end-stepTop<=bottom-top ? stepTop : rect.top;
  if (end>bottom) chapter.scrollTop+=end-bottom;
  else if (start<top) chapter.scrollTop-=top-start;
}
