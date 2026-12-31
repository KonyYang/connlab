import { Fragment, useState, type KeyboardEvent } from 'react';
import type { ChapterPattern, ReportTableNote, TableDifference, TablePosition } from '../../api/reportChapters';
import { UiIcon } from '../../components/common/UiIcon';
import { protectionHint, ReadOnlyTable } from './TableProtection';
import {useInternalReport} from './reportContentMode';
import { ActionButton,IconButton } from '../../components/common/Actions';
import {useTablePlan} from './ReportTablePlan';
import { isMethodTable, MethodSourcePicker } from './MethodTable';
import { displayText } from './wordingBody';
import { ReportDialog } from './ReportDialog';
import { alignMarker, at, linkedNote, sameCell, tableGeometry, updateCellRows, updatedText, updateTable,
  type TableBlock, type TableDraft } from './reportTables';

type TextProps = {
  submit?:(anchor:HTMLElement)=>void;
  label:string; value:string; change:(text:string)=>void; focus?:()=>void;
  leave?:()=>void; placeholder?:string; rows?:number;
};

// The mirror fits the visible Word paragraphs without measuring every textarea on each keypress.
export function ReportTableText({label,value,change,focus,leave,placeholder,rows=1,submit}:TextProps) {
  const visible=displayText(value);
  function key(event:KeyboardEvent<HTMLTextAreaElement>) {
    if (event.nativeEvent.isComposing) return;
    if (submit && event.key==='Enter' && !event.shiftKey) {
      event.preventDefault();
      submit(event.currentTarget);
      return;
    }
    if (event.key==='Escape' && leave) {event.preventDefault();leave();}
    if (event.key!=='Enter' || !event.shiftKey) return;
    event.preventDefault();
    const input=event.currentTarget;
    const start=input.selectionStart;
    change(value.slice(0,start)+'\u2028'+value.slice(input.selectionEnd));
    requestAnimationFrame(()=>{ if (input.isConnected) input.setSelectionRange(start+1,start+1); });
  }
  return <div className="rt-text">
    <span aria-hidden="true">{visible+'\u200b'}</span>
    <textarea rows={rows} aria-label={label} value={visible} placeholder={placeholder}
      onFocus={focus} onKeyDown={key} onChange={event=>{focus?.();change(updatedText(value,event.currentTarget));}}/>
  </div>;
}

type GridProps = {
  draft:TableDraft; block:TableBlock; rows:string[][]; notes:ReportTableNote[]; index:number;
  active?:TablePosition; choose:(position:TablePosition)=>void; highlighted?:ReportTableNote;
};

function sizing(block:TableBlock, sequence:boolean, columns:number) {
  if (!sequence) {
    return {widths:columns===4 ? [21,16,32,31] : [], minimum:columns===4 ? 670 : Math.min(1024,columns*130)};
  }
  if (columns<2) return {widths:[],minimum:200};
  const weights=Array.from({length:columns-1},(_,i)=>{
    const longest=Math.max(...block.rows.filter(row=>row.length===columns)
      .map(row=>(row[i+1]||'').replace(/^Group\s*/i,'').length),0);
    return Math.min(156,Math.max(44,14+7*longest));
  });
  const total=weights.reduce((a,b)=>a+b,0);
  const first=Math.max(28,Math.min(52,100*300/(total+300)));
  return {widths:[first,...weights.map(width=>(100-first)*width/total)], minimum:Math.max(390,230+total)};
}

// The server classified the loaded Word value. Its wording-only decision does
// not apply to a new unsaved value, even if the original was explicitly kept.
function differenceKind(difference:TableDifference,edited:boolean) {
  return difference.impact ? 'technical difference' : edited ? 'edited value to review' : 'wording difference';
}

function MatrixComparison({difference, value, edited, editable, close, keep, useMatrix}: {
  difference:TableDifference; value:string; edited:boolean; editable:boolean; close:()=>void; keep?:()=>void; useMatrix:()=>void;
}) {
  return <div className="rt-compare">
    <div><strong>Report</strong> {displayText(value) || '—'}</div>
    <div><strong>Matrix</strong> {displayText(difference.proposed) || '—'}</div>
    {difference.impact ? <div>{difference.impact}</div> :
      edited && <div>Check the edited value against the Matrix before release.</div>}
    {!editable && <div>Protected Word content. Check this difference in the report preview.</div>}
    <div className="rt-controls">
      {editable && <ActionButton size="compact" onClick={useMatrix}>Use Matrix</ActionButton>}
      {keep && <ActionButton size="compact" onClick={keep}>Keep report</ActionButton>}
      <ActionButton size="compact" variant="quiet" onClick={close}>Close</ActionButton>
    </div>
  </div>;
}

export function ReportTablesGrid({draft,block,rows,notes,index,active,choose,highlighted}:GridProps) {
  const internal=useInternalReport();
  const sequence=draft.chapter.number===4;
  const methods=!sequence && isMethodTable(block);
  const geometry=tableGeometry(block,sequence);
  const {widths,minimum}=sizing(block,sequence,geometry.columns);
  const [compare,setCompare]=useState<TablePosition>();
  const [protectedCell,showProtection]=useState<TablePosition>();
  const [history,setHistory]=useState<ChapterPattern[]>([]);
  const [reuse,setReuse]=useState<{row:number;trigger:HTMLElement}>();
  const edit=draft.edits[block.id];
  const plan=useTablePlan(draft,block,rows);
  const {spans,headers,columns}=geometry;
  const title=sequence ? 'Test sequence' : 'Test methods';
  const linked=highlighted?.links ?? [];
  const differences=(block.differences ?? []).map(d=>alignMarker(d,block,notes)).filter(({row,column,proposed})=>
    rows[row]?.[column]!==undefined && rows[row][column]!==proposed && !edit?.keep?.some(at(row,column)));
  const difference=differences.find(d=>sameCell(compare,d));

  function setValue(row:number,column:number,value:string) {
    const values=rows[row].slice();
    values[column]=value;
    updateTable(draft,block,{rows:updateCellRows(rows,row,[column],values)});
  }
  function canAdopt(d:TableDifference) {
    const marker=linkedNote(notes,d)?.marker;
    return !d.protected && block.editable && block.editable_cells[d.row]?.[d.column] &&
      (!marker || d.proposed!==marker);
  }
  function action(d:TableDifference,keep:boolean) {
    setCompare(undefined);
    if (keep) updateTable(draft,block,{keep:[...(edit?.keep ?? []),{row:d.row,column:d.column}]});
    else if (canAdopt(d)) setValue(d.row,d.column,d.proposed);
  }
  function cell(r:number,c:number) {
    const {start,width,height}=spans[r][c];
    if (!height) return null;
    const header=r<headers;
    const Tag=header ? 'th' : 'td';
    const position={row:r,column:c};
    const test=rows[r][0] || 'Row '+(r+1);
    const label=header ? rows[r][c] || 'Column '+(c+1) : test+' · '+geometry.label(c);
    const writable=block.editable && block.editable_cells[r]?.[c];
    const d=differences.find(at(r,c));
    const selected=linked.some(at(r,c));
    const headerLinked=header && r===headers-1 && linked.some(item=>item.column===c);
    const origin=draft.cells.find(item=>item.origin.block_id===block.id && item.origin.row===r && item.column===c)?.origin;
    const value=rows[r][c];
    const marker=linkedNote(notes,position)?.marker;
    const suffix=marker && value.trimEnd().endsWith(marker) ? value.slice(value.trimEnd().length-marker.length) : '';
    const text=suffix ? value.slice(0,-suffix.length) : value;
    const withMarker=(next:string)=>suffix && next.endsWith(suffix) ? next : next+suffix;
    const hint=!writable && block.editable ? protectionHint(block.protection?.[r]?.[c],internal) : undefined;
    const expanded=sameCell(protectedCell,position);
    const edited=value!==block.rows[r][c];
    const step=sequence && plan.edit && !header && c>0 && writable && sameCell(active,position) &&
      !/^samples?\s+(size|qty|quantity)\b/i.test(test.trim());
    const differenceLabel=d && ('Matrix '+differenceKind(d,edited)+' · '+label);
    const warn=d && (d.impact || edited);
    return <Tag key={c} colSpan={width} rowSpan={height} aria-label={header ? label : undefined}
      className={[!start && 'rt-first', d && sameCell(compare,d) && 'rt-comparing', selected && 'rt-linked', headerLinked && 'rt-marked'].filter(Boolean).join(' ')}
      title={hint}
      onClick={event=>{
        if (event.target!==event.currentTarget) return;
        if (writable) event.currentTarget.querySelector('textarea')?.focus();
        else if (hint) showProtection(expanded ? undefined : position);
      }}>
      <div className="rt-value">
        {writable ? <ReportTableText label={label} value={text} change={next=>setValue(r,c,withMarker(next))}
          submit={step && edited ? anchor=>plan.edit?.(position,anchor):undefined}
          focus={()=>choose(position)} /> : hint ?
          <button type="button" className="rt-locked" title={hint} aria-label={'Read-only · '+(header ? label : label+' · '+value)}
            aria-expanded={expanded} onClick={()=>showProtection(expanded ? undefined : position)}
            onBlur={()=>showProtection(undefined)}
            onKeyDown={e=>{if(e.key==='Escape') showProtection(undefined);}}>
            {displayText(text)}{suffix && <sup>{suffix}</sup>} <UiIcon name="lock"/>
          </button> : <span>{displayText(text)}</span>}
        {!hint && suffix && <sup>{suffix}</sup>}
        {d && <button type="button" className={'rt-matrix'+(warn?' rt-technical':'')}
          title={differenceLabel} aria-label={differenceLabel+' · '+(displayText(d.proposed)||'—')}
          aria-expanded={sameCell(compare,d)} onKeyDown={e=>{if(e.key==='Escape') setCompare(undefined);}}
          onClick={()=>setCompare(sameCell(compare,d) ? undefined : position)}>
          <span aria-hidden="true">{warn?'!':'≠'}</span>
        </button>}
      </div>
      {step && <IconButton icon={edited?'check':'plus'} variant="quiet" className="rs-sequence"
        label={(edited?'Review sequence change':'Edit test plan')+' · '+label}
        title={edited?'Review sequence change · Enter':'Insert, move or edit a test step'}
        onClick={event=>plan.edit?.(position,event.currentTarget)}/>}
      {hint && expanded && <small role="status">{hint}</small>}
      {methods && !header && !c && active?.row===r && block.editable && plan.edit &&
        <ActionButton icon="edit" variant="quiet" size="compact" aria-label={'Edit plan for '+test}
          onClick={event=>plan.edit?.(position,event.currentTarget)}>Edit plan</ActionButton>}
      {methods && !header && !c && active?.row===r && block.editable && block.editable_cells[r]?.slice(1).some(Boolean) &&
        <ActionButton icon="library" variant="quiet" size="compact" aria-label={'Reuse method for '+test}
          onClick={event=>setReuse({row:r,trigger:event.currentTarget})}>Reuse method…</ActionButton>}
      {origin && <small>From {origin.source_name} · Row {origin.source_row+1}</small>}
    </Tag>;
  }
  const review=difference && <MatrixComparison difference={difference} editable={canAdopt(difference)}
      edited={rows[difference.row][difference.column]!==block.rows[difference.row][difference.column]}
      value={rows[difference.row][difference.column]} close={()=>setCompare(undefined)}
      keep={!difference.impact && rows[difference.row][difference.column]===block.rows[difference.row][difference.column]
        ? ()=>action(difference,true) : undefined}
      useMatrix={()=>action(difference,false)}/>;
  function renderRow(row:string[],r:number) {
    const sample=sequence && /^samples?\s+(size|qty|quantity)\b/i.test(row[0]?.trim());
    return <tr key={r} className={sample ? 'rt-size' : active?.row===r && !sequence ? 'rt-active' : ''}>
      {row.map((_,c)=>cell(r,c))}
    </tr>;
  }
  return <>
    <ReadOnlyTable block={block}/>
    <div className={'rt-scroll '+(sequence ? 'rt-sequence' : 'rt-methods')}
      role="region" aria-label={title+' '+index+' scroll area'} tabIndex={0}>
      <table aria-label={title+' '+index} style={{minWidth:minimum}}>
        {!!widths.length && <colgroup>{widths.map((value,i)=><col key={i} style={{width:value+'%'}}/>)}</colgroup>}
        <thead>{rows.slice(0,headers).map(renderRow)}</thead>
        <tbody>{rows.slice(headers).map((row,i)=><Fragment key={i}>
          {renderRow(row,i+headers)}
          {review && difference?.row===i+headers && <tr><td colSpan={columns} className="rt-review">{review}</td></tr>}
        </Fragment>)}</tbody>
      </table>
    </div>
    {difference && difference.row<headers && review}
    {plan.editor}
    {reuse && <ReportDialog title={'Reuse method for '+rows[reuse.row][0]} busy={false}
      returnFocusTarget={reuse.trigger} onClose={()=>setReuse(undefined)}>
      <MethodSourcePicker projectId={draft.projectId} cancel={<ActionButton onClick={()=>setReuse(undefined)}>Cancel</ActionButton>}
        aliases={block.method_aliases} current={rows[reuse.row]} history={history} remember={setHistory}
        editable={block.editable_cells[reuse.row].map((allowed,column)=>
          allowed && !linkedNote(notes,{row:reuse.row,column}))} use={({pattern,row:source_row,values},fields)=>{
          const row=reuse.row;
          const origin={block_id:block.id,row,source_row,source_name:pattern.source_name,
            source_sha256:pattern.source_sha256,source_title:pattern.source_title};
          const remaining=draft.cells.filter(item=>item.origin.block_id!==block.id || item.origin.row!==row ||
            !fields.includes(item.column));
          for (const column of fields) {
            if (values[column]!==block.rows[row][column]) remaining.push({origin,column,value:values[column]});
          }
          updateTable(draft,block,{rows:updateCellRows(rows,row,fields,values)},remaining);
          setReuse(undefined);
        }}/>
    </ReportDialog>}
  </>;
}
