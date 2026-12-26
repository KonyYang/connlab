import {useLayoutEffect,useRef,type RefObject} from 'react';
import type {WorksheetPlan,WorksheetGroup,WorksheetRow} from '../../api/resultsWorksheet';
import type {WorksheetCell} from './useWorksheetAdoption';
import {locateTarget} from './worksheetComparison';
import {rowKey} from './worksheetEdits';

type Props={
  grid:RefObject<HTMLDivElement|null>; plan?:WorksheetPlan; group?:WorksheetGroup;
  activeKey?:string; requested?:WorksheetCell; canResume:boolean;
  selectStep:(group:WorksheetGroup,row:WorksheetRow)=>void;
};

// Consume each deliberate resume once. Detail checks, autosaves and selection
// changes must not send the engineer back to the previously edited cell.
export function useWorksheetResume({grid,plan,group,activeKey,requested,canResume,selectStep}:Props) {
  const consumed=useRef<WorksheetCell|undefined>(undefined);
  useLayoutEffect(()=>{
    const table=grid.current;
    if (!requested || consumed.current===requested || !canResume || !plan || !table ||
        table.closest('[hidden],[inert]') || document.querySelector('dialog[open],[aria-modal="true"]')) return;
    const found=locateTarget(plan,requested.step);
    if (!found) return;
    const {row}=found;
    if (found.group!==group || activeKey!==rowKey({group_id:group.id,row_id:row.row_id,step_token:row.token})) {
      selectStep(found.group,row);
      return;
    }
    const field=table.querySelector<HTMLTextAreaElement>('tr.is-target textarea[data-field="'+requested.field+'"]:enabled');
    if (!field) return;
    consumed.current=requested;
    field.focus({preventScroll:true});
    field.setSelectionRange(field.value.length,field.value.length);
    field.scrollIntoView?.({block:'nearest',inline:'nearest'});
  },[plan,group,activeKey,requested,canResume,grid,selectStep]);
}
