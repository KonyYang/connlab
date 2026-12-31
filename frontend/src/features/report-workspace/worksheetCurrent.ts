import type {TemperatureCheck,WorksheetRow} from '../../api/resultsWorksheet';
import type {TestedInput} from '../../api/tested';
import type {Entry,Row} from './worksheetEdits';
import {rowKey} from './worksheetReplies';

export type DirectDecision=NonNullable<TestedInput['outcome']>;

export function decisionFor(comment:string):DirectDecision|undefined {
  switch(comment.trim().toLowerCase().replace(/[.。]+$/,'')) {
    case 'pass': return 'pass';
    case 'fail': case 'failed': return 'fail';
  }
}

export function resultOptions(row:WorksheetRow,current=false) {
  if (!row.qualitative || row.metrics?.length) return [];
  const specific=row.category==='Coding' || row.category==='Mis-mating';
  const choices=[row.normal_result,...(!current?row.normal_alternatives??[]:[]),
    ...(!current || specific?row.wordings??[]:[])];
  return [...new Set(choices.filter((text):text is string=>!!text?.trim()))];
}

function selectedReading(check:TemperatureCheck,token?:string) {
  if (check.source_token || !token || !check.options?.length) return check;
  const match=check.options.filter(source=>source.source_token===token);
  if (match.length!==1) return check;
  return {...check,max_rise:match[0].max_rise,source_token:token,issue:undefined};
}

export function temperatureByStep(checks?:TemperatureCheck[],selections?:ReadonlyMap<string,string>) {
  const results=new Map<string,TemperatureCheck>();
  for (const check of checks ?? []) {
    const key=rowKey(check);
    // A duplicate target is not a usable source, even if the readings match.
    results.set(key,results.has(key)?{...check,unit:undefined,source_token:undefined,
      options:undefined,issue:'Compare the measurements for this step.'}:selectedReading(check,selections?.get(key)));
  }
  return results;
}

const decimal=/^\d+(?:\.\d+)?$/;
const degrees=(s:string)=>/^(\d+(?:\.\d+)?)\s*°\s*C$/u.exec(s.normalize('NFKC').trim())?.[1];
export function displayReading(input:string,check?:TemperatureCheck) {
  return check?.unit==='°C' && decimal.test(input) ? input+' °C' : input;
}

// This mirrors the visible reading, not a decision. A signature also requires
// the server to recheck the exact source, current, samples and test round.
function compare(a:string,b:string) {
  const split=(input:string)=>input.replace(/^0+(?=\d)/,'').split('.');
  const [x,xa='']=split(a),[y,ya='']=split(b);
  const width=Math.max(xa.length,ya.length);
  const dx=x+xa.padEnd(width,'0'),dy=y+ya.padEnd(width,'0');
  return x.length-y.length || (dx===dy?0:dx<dy?-1:1);
}
export function readingMatches(reading:string,check?:TemperatureCheck) {
  if (!check?.source_token || check.issue || check.unit!=='°C' ||
      !check.max_rise || !check.limit || !decimal.test(check.limit) || !decimal.test(check.max_rise)) return false;
  const value=degrees(reading);
  return !!value && compare(value,check.max_rise)===0 && compare(value,check.limit)<0;
}
export function temperatureSuggestion(value:Row,entry:Entry|undefined,check?:TemperatureCheck) {
  const saved=entry?.saved;
  return !value.comment && !value.base_comment && !saved?.comment && !saved?.decision && !saved?.revocation &&
    !saved?.body_fields?.comment && !saved?.retest_review && !saved?.quick_issue &&
    !entry?.needsRefresh && !entry?.uncertainWrite && readingMatches(value.result,check);
}

export function reviewReading(value:Row,check?:TemperatureCheck) {
  if (check?.options?.length && !check.source_token) return 'Choose the measurement source for this step.';
  if (!check || !value.result.trim() || readingMatches(value.result,check)) return '';
  // Compare the transcription only against an unambiguous strict limit.
  // The retained source can have its own, separate outcome.
  const entered=degrees(value.result);
  if (entered && check.unit==='°C' && check.limit && decimal.test(check.limit) && compare(entered,check.limit)>=0)
    return 'Pass requires a temperature rise below '+check.limit+' °C.';
  if (check.issue) return check.issue;
  if (!check.unit) return 'Check the unit for this reading.';
  if (!check.source_token) return 'Check the measurement source.';
  if (check.max_rise && check.limit && compare(check.max_rise,check.limit)>=0)
    return 'The measured rise must be below '+check.limit+' °C to pass.';
  return 'Check this reading against the measured peak'+(check.max_rise?' of '+check.max_rise+' °C.':'.');
}
