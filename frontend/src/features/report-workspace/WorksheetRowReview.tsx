import {useLayoutEffect, useRef, useState} from 'react';
import type {WorksheetWord} from '../../api/resultsWorksheet';
import {ActionButton, IconButton} from '../../components/common/Actions';
import {UiIcon, type UiIconName} from '../../components/common/UiIcon';
import type {Row} from './worksheetEdits';
import './WorksheetRowReview.css';

type Indicator={label:string;icon:UiIconName;mark?:UiIconName};
const states={
  none:{label:'Not written',icon:'file'},
  ready:{label:'Ready for Word',icon:'file-export'},
  verified:{label:'Verified in Word',icon:'file',mark:'check'},
  written:{label:'Text in Word',icon:'file'},
  manual:{label:'Word original',icon:'file',mark:'edit'},
  previous:{label:'Previous result in Word',icon:'file',mark:'clock'},
  conflict:{label:'Word conflict',icon:'file',mark:'warning'},
  specialist:{label:'Professional result not adopted',icon:'lock'},
} as const satisfies Record<string,Indicator>;
export type DocumentState=keyof typeof states;

export function WordIndicator({state,token,vacant,open,toggle}:{
  state:DocumentState; token:string; vacant:boolean; open:boolean; toggle:()=>void;
}) {
  const {label,icon,mark}:Indicator=states[state];
  return <button type="button" className="c6-document" data-state={state} data-vacant={vacant}
    title={label+(vacant?' · No Word file':'')+(open?' · Close comparison':' · Compare Word and worksheet')}
    aria-label={'Step '+token+' · '+label} aria-expanded={open} onClick={toggle}>
    <UiIcon name={icon}/>{mark && <UiIcon name={mark}/>}
  </button>;
}

type Props={
  mode:'source'|'withdraw'; state:DocumentState; word:WorksheetWord; unmatched:boolean;
  base:Row; value:Row; version?:number; suggestedResult?:string; confirmation?:string; close:()=>void; withdraw?:()=>void;
};

function compareSource({state,word,unmatched,base,value,version,suggestedResult,confirmation,close}:Props) {
  const missing=word.status==='none' || word.status==='preparing';
  const issue=missing?'No project Word file':word.status==='unavailable'?'Word unavailable':
    unmatched?'No unique Word row':word.status==='unbound' && !word.groups.length?'No linked Word file':'';
  return <>
    <div className="c6-compare-head">
      <strong>Step {value.step_token} · {states[state].label}</strong>
      {!missing && <span title={word.file_name}>{word.file_name}</span>}
      <IconButton icon="close" label="Close comparison" variant="quiet" onClick={close}/>
    </div>
    <div className="c6-compare-values">
      <span/><span>Result</span><span>Comment</span>
      <span>Word original</span>
      {issue ? <span className="c6-unavailable">{issue}</span> :
        <><bdi>{base.result || '(blank)'}</bdi><bdi>{base.comment || '(blank)'}</bdi></>}
      <span>Worksheet {version!==undefined && <span>v{version}</span>}</span>
      <bdi>{value.result || (suggestedResult?<em>{suggestedResult} (suggested)</em>:'(blank)')}</bdi>
      <bdi>{value.comment || (suggestedResult?<em>Pass (suggested)</em>:'(blank)')}</bdi>
      {confirmation && <><span>Confirmation</span><bdi className="c6-wide">{confirmation}</bdi></>}
      {value.observation_mode==='separate' && value.observation &&
        <><span>Observation</span><bdi className="c6-wide">{value.observation}</bdi></>}
    </div>
  </>;
}

export function WorksheetRowReview(props:Props) {
  const {mode,base,value,close,withdraw}=props;
  const panel=useRef<HTMLDivElement>(null);
  const [columns,setColumns]=useState(7);
  const source=mode==='source';
  const hasWord=!!(base.result || base.comment || props.state==='verified');
  useLayoutEffect(()=>{
    // Compact mode removes two cells from layout. Avoid creating phantom columns.
    const headers=panel.current?.closest('table')?.tHead?.rows[0]?.cells;
    if (!headers?.[2] || typeof ResizeObserver==='undefined') return;
    const align=()=>setColumns(Array.from(headers).filter(cell=>cell.offsetWidth).length || headers.length);
    align();
    const observer=new ResizeObserver(align);
    observer.observe(headers[2]);
    return ()=>observer.disconnect();
  },[]);
  useLayoutEffect(()=>{
    // Keep focus away from the destructive choice when the checkbox opened it.
    panel.current?.focus({preventScroll:true});
    panel.current?.scrollIntoView?.({block:'nearest',inline:'nearest'});
  },[mode]);
  return <tr className="c6-row-detail"><td colSpan={columns}>
    <div className={'c6-inline '+(source?'c6-compare':'c6-withdraw')} ref={panel} tabIndex={-1}
      role={source?'region':'group'} aria-label={source?'Compare Word':'Withdraw step '+value.step_token}
      onKeyDown={event=>{
        if (event.key==='Escape') {event.preventDefault();event.stopPropagation();close();}
      }}>
      {source ? compareSource(props) : <>
        <span><strong>Withdraw step {value.step_token}?</strong> {hasWord
          ? 'The previous result stays in Word and needs review. Your input is kept.'
          : 'Your input is kept. Confirm this step individually after review.'}</span>
        <ActionButton icon="close" size="compact" onClick={close}>Cancel</ActionButton>
        <ActionButton icon="undo" size="compact" variant="risk" disabled={!withdraw} onClick={withdraw}>
          Withdraw step {value.step_token}</ActionButton>
      </>}
    </div>
  </td></tr>;
}
