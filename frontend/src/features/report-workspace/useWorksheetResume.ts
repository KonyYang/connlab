import {useLayoutEffect,useRef,type RefObject} from 'react';
import type {WorksheetPlan,WorksheetGroup,WorksheetRow} from '../../api/resultsWorksheet';
import type {WorksheetCell} from './useWorksheetAdoption';
import {locateTarget} from './worksheetComparison';
import {rowKey} from './worksheetEdits';
import {revealWorksheetField} from './worksheetViewport';

type Props={
  grid:RefObject<HTMLDivElement|null>; plan?:WorksheetPlan; group?:WorksheetGroup;
  activeKey?:string; requested?:WorksheetCell; canResume:boolean;
  onResume?:(cell:WorksheetCell)=>void; loaded:boolean;
  selectStep:(group:WorksheetGroup,row:WorksheetRow)=>void;
};

// Consume each deliberate resume once. Detail checks, autosaves and selection
// changes must not send the engineer back to the previously edited cell.
export function useWorksheetResume({grid,plan,group,activeKey,requested,canResume,selectStep,onResume,loaded}:Props) {
  useEditorVisibility(grid,group);
  const consumed=useRef<WorksheetCell|undefined>(undefined);
  const compactField=useRef<HTMLTextAreaElement|null>(null);
  useLayoutEffect(()=>{
    // Measure the wrapped receipt after it replaces the progress message,
    // before the first success frame. Keep the step above its input in view.
    const field=compactField.current;
    if (onResume || !field) return;
    compactField.current=null;
    const chapter=field.closest<HTMLElement>('.report-editor-detail');
    if (chapter && document.activeElement===field) {
      field.scrollIntoView?.({block:'center',inline:'nearest'});
      revealWorksheetField(field,chapter);
    }
  },[onResume]);
  useLayoutEffect(()=>{
    const table=grid.current;
    if (!requested || consumed.current===requested || !plan || !loaded) return;
    const finish=()=>{
      consumed.current=requested;
      onResume?.(requested);
    };
    const found=locateTarget(plan,requested.step);
    if (!found || !canResume || !table || table.closest('[hidden],[inert]') ||
        document.querySelector('dialog[open],[aria-modal="true"]')) {
      if (onResume) finish();
      return;
    }
    // The user may already be browsing another control while the verified
    // worksheet is being read. A completed save must not redirect that input.
    const owner=document.activeElement;
    // Even a different row in this table now owns both focus and step tools.
    if (onResume && owner && owner!==document.body && !owner.matches(':disabled')) return finish();
    const {row}=found;
    if (found.group!==group || activeKey!==rowKey({group_id:group.id,row_id:row.row_id,step_token:row.token})) {
      selectStep(found.group,row);
      return;
    }
    const field=table.querySelector<HTMLTextAreaElement>('tr.is-target textarea[data-field="'+requested.field+'"]:enabled');
    if (!field || field.readOnly) {
      if (onResume) finish();
      return;
    }
    field.focus({preventScroll:true});
    if (document.activeElement===field) {
      const selection=!onResume && requested.selection;
      if (selection && field.value===selection.text) field.setSelectionRange(selection.start,selection.end,selection.direction);
      else field.setSelectionRange(field.value.length,field.value.length);
      const bar=onResume && field.closest('.report-editor')?.querySelector('.report-save-bar');
      if (bar && getComputedStyle(bar).position==='sticky') compactField.current=field;
      else field.scrollIntoView?.({block:'nearest',inline:'nearest'});
    }
    finish();
  },[plan,group,activeKey,requested,canResume,grid,selectStep,onResume,loaded]);
}

// When the worksheet changes from a table to labelled rows the focused
// textarea survives, but its row can move outside either scroll region.
function useEditorVisibility(grid:Props['grid'],group?:WorksheetGroup) {
  useLayoutEffect(()=>{
    const table=grid.current;
    if (!table) return;
    const chapter=table.closest<HTMLElement>('.report-editor-detail');
    let frame:number|undefined;
    let width=table.clientWidth;
    let height=chapter?.clientHeight;
    const reveal=(beforePaint=false)=>{
      const field=document.activeElement;
      if (!(field instanceof HTMLTextAreaElement) || !table.contains(field) || !field.dataset.field) return;
      if (frame!==undefined) cancelAnimationFrame(frame);
      const align=()=>{
        frame=undefined;
        if (document.activeElement!==field || !table.contains(field) || table.closest('[hidden],[inert]') ||
            document.querySelector('dialog[open],[aria-modal="true"]')) return;
        revealWorksheetField(field,chapter);
      };
      // The resize observer already runs after layout. Align in that frame,
      // then allow sticky column headings to settle after the scroll.
      if (beforePaint) align();
      frame=requestAnimationFrame(align);
    };
    const observer=typeof ResizeObserver==='undefined' ? undefined : new ResizeObserver(()=>{
      if (width===table.clientWidth && height===chapter?.clientHeight) return;
      width=table.clientWidth;
      height=chapter?.clientHeight;
      reveal(true);
    });
    observer?.observe(table);
    if (chapter) observer?.observe(chapter);
    const onResize=()=>reveal();
    window.addEventListener('resize',onResize);
    return ()=>{
      window.removeEventListener('resize',onResize);
      observer?.disconnect();
      if (frame!==undefined) cancelAnimationFrame(frame);
    };
  },[grid,group]);
}
