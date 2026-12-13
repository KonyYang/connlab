import { figureLabel } from '../../api/sampleGallery';

const months = 'January February March April May June July August September October November December'.split(' ');
const pending = '[To be confirmed]';
const token = /^(?:\[RECEIVED SAMPLES DATE\]|\[To be confirmed\]|DDMMMYYYY|\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4}|\d{1,2}[-/ .]?[a-z]{3,9}[-/ .]?\d{4}|[a-z]{3,9}(?:\.\s*|\s+)\d{1,2}(?:,?\s+\d{4})?)/i;
const marker = /^(?:\[|DDMMMYYYY)/i;
export const receiptLine = /\breceived\b|\breceipt\b|\[RECEIVED SAMPLES DATE\]/i;
export const fixedNote = 'Above information was supplied by the requestor.';
export const inspection = 'Prior to testing, the samples were examined at low magnification and judged to be acceptable for testing.';
type DateToken = {raw:string; iso:string; partial:boolean};
type Receipt = {before:string; after:string; dates:DateToken[]};

function dateISO(raw:string, sharedYear?:number) {
  if (marker.test(raw)) return '';
  const ymd = /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/.exec(raw);
  const mdy = /^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$/.exec(raw);
  const words = /^([a-z]+)[.\s]+(\d{1,2})(?:,?\s+(\d{4}))?$/i.exec(raw);
  const dayFirst = /^(\d{1,2})[-/ .]?([a-z]{3,9})[-/ .]?(\d{4})$/i.exec(raw);
  if (mdy && Number(mdy[2]) <= 12 && Number(mdy[1]) !== Number(mdy[2])) return;
  const name = (words?.[1] ?? dayFirst?.[2] ?? '').toLowerCase();
  const month = name ? 1 + months.findIndex(m => [m.toLowerCase(),m.slice(0,3).toLowerCase()].includes(name))
    : Number(ymd?.[2] ?? mdy?.[1]);
  const day = Number(ymd?.[3] ?? mdy?.[2] ?? words?.[2] ?? dayFirst?.[1]);
  const year = Number(ymd?.[1] ?? mdy?.[3] ?? words?.[3] ?? dayFirst?.[3] ?? sharedYear);
  const result = new Date(Date.UTC(year,month-1,day));
  if (result.getUTCFullYear() === year && result.getUTCMonth() === month-1 && result.getUTCDate() === day)
    return result.toISOString().slice(0,10);
}

// Only consume a contiguous date list governed by the receipt clause. Inspection,
// revision and test dates in the rest of the Word paragraph belong to its author.
export function parseReceipt(text:string):Receipt|undefined {
  const starts = Array.from(text.matchAll(/\b(?:receive[ds]?|receipt)\b[^.!?;,\[\]\d\n]{0,80}?(?:\bon\b|\bdated?\b|:)\s*/gi))
    .map(match => match.index! + match[0].length).filter(i => token.test(text.slice(i)));
  if (!starts.length && /\[RECEIVED SAMPLES DATE\]/i.test(text)) starts.push(text.search(/\[RECEIVED SAMPLES DATE\]/i));
  if (starts.length !== 1) return;
  const before = text.slice(0,starts[0]);
  let after = text.slice(starts[0]);
  const tokens:string[] = [];
  while (token.test(after)) {
    const raw = token.exec(after)![0];
    tokens.push(raw);
    after = after.slice(raw.length);
    const join = /^(?:\s*,\s*(?:and\s+)?|\s+(?:and|&)\s+|\s*&\s*)/i.exec(after);
    if (!join) break;
    after = after.slice(join[0].length);
    if (!token.test(after)) return;
  }
  if (!tokens.length || !/^\s*(?:$|[.!?]|\n)/.test(after)) return;
  const dates:DateToken[] = [];
  const sharedYear = Number(tokens.at(-1)?.match(/\d{4}$/)?.[0]);
  let previous = 0, shared = false;
  for (const raw of tokens) {
    const partial = !marker.test(raw) && !/\d{4}/.test(raw);
    const iso = dateISO(raw,sharedYear);
    if (iso === undefined) return;
    shared ||= partial;
    if (shared && (Number(iso.slice(0,4)) !== sharedYear || Number(iso.slice(5,7)) < previous)) return;
    previous = Number(iso.slice(5,7));
    dates.push({raw, iso, partial});
  }
  return {before, after, dates};
}

export function setDates(parts:Receipt, values:string[]) {
  const dates = values.map(value => {
    if (!value) return pending;
    const existing = parts.dates.find(item => item.iso === value && !item.partial);
    if (existing) return existing.raw;
    const [year,month,day] = value.split('-');
    return months[+month-1].slice(0,3)+' '+day+', '+year;
  });
  const list = dates.length > 1 ? dates.slice(0,-1).join(', ')+' and '+dates.at(-1) : dates[0] || pending;
  return parts.before + list + parts.after;
}

export function receiptProblem(changes:{text?:string}[]) {
  for (const {text} of changes) {
    if (!text || !receiptLine.test(text)) continue;
    const parts = parseReceipt(text);
    if (parts && parts.dates.length > 1 && parts.dates.some(date => !date.iso))
      return 'Enter or remove the empty receipt date before continuing.';
  }
  return '';
}

export function previewLead(text:string, start:number, count:number, original=text) {
  const pattern = /(Details of the submitted samples are given in the table below)(?: and illustrated in Figures?\s+(\d+)(?:\s*(?:[&~～–-]|and|to)\s*(\d+))?)?\./i;
  return text.replace(pattern, (sentence,lead,first,last) => {
    if (original !== text && first && original.match(pattern)?.[0] !== sentence) return sentence;
    if (first && Number(first) === start && Number(last ?? first) === start+count-1) return sentence;
    return lead+(count ? ' and illustrated in '+figureLabel(start,count) : '')+'.';
  });
}
