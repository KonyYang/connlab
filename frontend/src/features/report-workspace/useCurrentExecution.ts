import {useLayoutEffect,useRef,useState} from 'react';
import {ApiRequestError} from '../../api/client';
import type {WorksheetIdentity} from '../../api/resultsWorksheet';
import {beginProgressChange,resultChanged} from '../../api/reportEvidenceChanges';
import {publishTested,recordTested,type TestedCommand,type TestedRow,type TestedSnapshot} from '../../api/tested';
import {runtimeSessionStorage as tab} from '../../runtimeEnvironment';
import {renumbered,rowKey} from './worksheetReplies';
import type {Confirmation} from './testedResults';

type Attempt={command:TestedCommand;error?:string;refresh?:boolean;waitingForSave?:boolean};
const uncertain='Done was not verified. Retry the same change.';

function recover(scope:string):Attempt[] {
  try {
    const saved:TestedCommand[]=JSON.parse(tab.getItem(scope) ?? '[]');
    return saved.map(command=>({command,error:uncertain}));
  } catch {return [];}
}

function concerns(command:TestedCommand,row:WorksheetIdentity) {
  return row.group_id===command.group_id && (command.action==='undo' || !command.row_id ||
    row.row_id===command.row_id && row.step_token===command.step_token);
}

// Only outstanding changes need a local receipt. The project write queue orders
// POSTs, and the server checks concurrent changes against each selected step.
export function useCurrentExecution(scope:string,project:string,enabled:boolean,view:Confirmation|undefined,
    update:(snapshot:TestedSnapshot)=>void,refresh:()=>void) {
  const storage='current-tested:'+scope;
  const [attempts,setAttempts]=useState(()=>recover(storage));
  const flushing=useRef<Promise<void>|undefined>(undefined);
  const editor=view?.edits;
  useLayoutEffect(()=>{
    if (!enabled) return;
    const retry=attempts.filter(item=>!item.refresh && !item.waitingForSave).map(item=>item.command);
    try {
      if (retry.length) tab.setItem(storage,JSON.stringify(retry));
      else tab.removeItem(storage);
    } catch { /* The active editor still retains the request for retry. */ }
  },[attempts,enabled,storage]);

  function replace(command:TestedCommand,next?:Attempt) {
    setAttempts(old=>{
      const rest=old.filter(item=>item.command.request_id!==command.request_id);
      return next?[...rest,next]:rest;
    });
  }
  async function submit(command:TestedCommand) {
    if (!enabled || !view || view.locked || !editor) return;
    const finish=beginProgressChange(project,command.request_id);
    let sent=false;
    try {
      const affected=()=>[...editor.snapshot.values()].filter(item=>concerns(command,item.value));
      if (view.flush && affected().some(item=>item.status==='pending' || item.status==='saving')) {
        replace(command,{command,waitingForSave:true});
        flushing.current??=view.flush(new AbortController().signal).finally(()=>{flushing.current=undefined;});
        await flushing.current;
      }
      // Failed drafts already show their own retry action in the row. Never
      // persist or replay a confirmation on a different or unsaved revision.
      if (editor.matrixMoved || affected().some(item=>item.status==='failed' || item.status==='rejected' || item.status==='conflict')) {
        replace(command);
        return;
      }
      if (affected().some(item=>item.status || item.needsRefresh || item.uncertainWrite))
        throw new Error('Save or resolve the affected result before changing Done.');
      replace(command,{command});
      sent=true;
      const {adopted=[],...receipt}=await recordTested(project,command);
      if (receipt.project_id!==project || !receipt.matrix_id || !Number.isSafeInteger(receipt.revision) ||
          !Number.isInteger(receipt.changed) || !Array.isArray(receipt.rows)) throw new Error(uncertain);
      const samePlan=receipt.matrix_id===command.matrix_id;
      if (samePlan && receipt.revision<command.revision) throw new Error(uncertain);
      if (!samePlan || receipt.retargeted_request_id!==undefined || receipt.retargeted_step!==undefined) {
        if (!command.request_id || receipt.retargeted_request_id!==command.request_id ||
            command.action==='undo' || !command.row_id) throw new Error(uncertain);
        const target=receipt.retargeted_step;
        if (samePlan && (!target || !renumbered(command,target))) throw new Error(uncertain);
        if (target) {
          const matches=receipt.rows.filter(row=>rowKey(row)===rowKey(target));
          if (matches.length!==1 || (matches[0].state==='tested')!==(command.action==='test') ||
              adopted.some(row=>rowKey(row)!==rowKey(target))) throw new Error(uncertain);
        }
        editor.savedOnUpdatedMatrix(samePlan?target:undefined);
        if (receipt.snapshot_failed) editor.importSnapshot(true);
        replace(command);
        view.onEdit?.('changed');
        resultChanged(project,'draft');
        return;
      }
      if (adopted.some(row=>!concerns(command,row) || !receipt.rows.some(item=>rowKey(item)===rowKey(row))))
        throw new Error(uncertain);
      const group=view.groups.get(command.group_id);
      const targets=new Map(group?.targets?.map(item=>[item.key,item.current]));
      const fresh=adopted.flatMap(row=>{
        const local=editor.snapshot.get(rowKey(row));
        const base=targets.get(rowKey(row));
        if (!base || base.base_result || base.base_comment || local?.status || local?.needsRefresh ||
            (local?.saved?.version ?? 0)>=row.version) return [];
        // The execution service does not open a report. Only an empty pair
        // in the already displayed internal table can accept a fresh result.
        return [row.basis==='none'?{...row,basis:base.basis}:row];
      });
      if (fresh.length) editor.acceptResults(fresh);
      if (receipt.changed || adopted.length) {
        view.onEdit?.('changed');
        resultChanged(project,'draft');
      }
      if (receipt.snapshot_failed) editor.importSnapshot(true);
      update(receipt);
      publishTested(receipt);
      replace(command);
    } catch (cause) {
      const rejected=!sent || cause instanceof ApiRequestError && cause.status<500;
      replace(command,{command,error:rejected && cause instanceof Error?cause.message:uncertain,refresh:rejected});
    } finally {finish();}
  }
  function change(command:TestedCommand) {
    const retained=view?.groups.get(command.group_id)?.targets?.flatMap(({key,current})=>
      concerns(command,current) && !editor?.snapshot.get(key)?.saved && (current.base_result || current.base_comment)
        ?[{row_id:current.row_id,step_token:current.step_token}]:[]);
    if (command.action==='test' && retained?.length)
      command={...command,preserve_values:command.row_id?true:retained};
    void submit({...command,current_execution:true});
  }
  const active=enabled?attempts:[];
  return {change,pending:active.some(item=>!item.refresh),
    forRow:(row:TestedRow)=>active.find(item=>concerns(item.command,row)),
    forGroup:(id:string)=>active.some(item=>item.command.group_id===id),
    errors:active.filter(item=>item.error),
    retry:({command,refresh:reload}:Attempt)=>{
      if (reload) {replace(command);refresh();}
      else void submit(command);
    }};
}
