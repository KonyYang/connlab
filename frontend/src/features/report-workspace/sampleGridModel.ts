import type { ChapterBlock, ChapterEdit, SampleColumn, SampleGridState } from '../../api/reportChapters';

export type Table = Extract<ChapterBlock,{kind:'table'}>;
export type Sheet = {
  columns: SampleColumn[];
  lines: {id:string; cells:string[]}[];
};
export const presets: [SampleColumn['role'],string][] = [
  ['lot','Lot Info.'], ['base','Base material'], ['plating','Contact plating'],
  ['lubricant','Contact lubricant'], ['housing','Housing material'],
];
export const required = (column:SampleColumn) => ['part','description'].includes(column.role);
const newId = () => crypto.randomUUID();
export const visibleColumns = (sheet: Sheet) => sheet.columns.filter(c => !c.hidden);
export const sampleLabels = (sheet:Sheet) => sheet.columns.map(c => c.label.trim().toLowerCase());

export function sampleGridProblem(edits:ChapterEdit[]) {
  for (const {sample_grid:grid} of edits) {
    if (!grid) continue;
    const labels=grid.columns.map(c=>c.label.trim().toLowerCase());
    if (labels.includes('') || new Set(labels).size!==labels.length)
      return 'Double-click a sample heading to give each column a distinct, nonempty name.';
    const invalid=grid.columns.find(c=>c.width!==null && (!Number.isFinite(c.width) || c.width<5 || c.width>500));
    if (invalid) return 'Set the width of '+invalid.label+' to 5–500 mm or clear it for automatic sizing.';
  }
  return '';
}

export function sampleRows(block?:Table, draft?:ChapterEdit) {
  if (!block) return [];
  const grid = draft?.sample_grid ?? block.sample_grid;
  const cols = grid?.columns.filter(c => !c.hidden);
  const part = cols ? cols.findIndex(c => c.role === 'part') : 1;
  const name = cols ? cols.findIndex(c => c.role === 'description') : 0;
  return (draft?.rows ?? block.rows).slice(1).flatMap((line,i) => {
    const code = line[part]?.trim();
    if (!code) return [];
    const id = grid?.row_ids[i] ?? 'r' + (i+1);
    const original = block.sample_grid?.row_ids.indexOf(id) ?? i;
    return [{row:i+1, id, part:code, description:line[name] ?? '', originalRow:original<0?undefined:original+1}];
  });
}

export function readSheet(block:Table, draft?:ChapterEdit):Sheet {
  const grid = draft?.sample_grid ?? block.sample_grid!;
  const rows = draft?.rows ?? block.rows;
  const lines = rows.slice(1).map((data,i) => {
    let visible = 0;
    const cells = grid.columns.map(c => c.hidden ? c.values?.[i] ?? '' : data[visible++] ?? '');
    return {id:grid.row_ids[i], cells};
  });
  return {columns:grid.columns.map(({values:_, ...rest}) => rest), lines};
}

export function serializeSheet(sheet:Sheet):Pick<ChapterEdit,'rows'|'sample_grid'> {
  const shown = visibleColumns(sheet);
  const offsets = shown.map(col => sheet.columns.indexOf(col));
  const state:SampleGridState = {
    row_ids: sheet.lines.map(r => r.id),
    columns:sheet.columns.map((c,i) => c.hidden ? {...c, values: sheet.lines.map(row => row.cells[i])} : c),
  };
  return {sample_grid:state, rows:[shown.map(c => c.label), ...sheet.lines.map(r => offsets.map(i => r.cells[i]))]};
}

export function columnChange(sheet:Sheet, col:number, change:Partial<SampleColumn>) {
  return {...sheet, columns:sheet.columns.map((c,i) => i===col?{...c,...change}:c)};
}

export function addColumn(sheet:Sheet, label:string, role:SampleColumn['role']='custom'):Sheet {
  const col:SampleColumn = {label, role, hidden:false, width:null, id:newId()};
  return {columns:[...sheet.columns,col], lines:sheet.lines.map(row => ({...row,cells:[...row.cells,'']}))};
}

export function addRow(sheet:Sheet, at=sheet.lines.length, source?:number):Sheet {
  // Duplicate hidden cells as well, but photo links belong to the source row only.
  const cells=source===undefined ? sheet.columns.map(()=>'') : [...sheet.lines[source].cells];
  const lines=sheet.lines.slice();
  lines.splice(at,0,{id:newId(),cells});
  return {...sheet,lines};
}

export function nextHeading(sheet:Sheet) {
  const names=sampleLabels(sheet);
  let n=sheet.columns.length+1;
  while (names.includes('column '+n)) n++;
  return 'Column '+n;
}

export function move<T>(items:T[], from:number, to:number | null) {
  const next = items.slice();
  const [removed] = next.splice(from,1);
  if (to !== null) next.splice(to,0,removed);
  return next;
}

export function moveColumn(sheet:Sheet, from:number, to:number|null): Sheet {
  return {columns:move(sheet.columns,from,to),lines:sheet.lines.map(line=>({...line,cells:move(line.cells,from,to)}))};
}

// Excel uses tab-separated plain text, with double-quoted multiline cells and doubled literal quotes.
export function clipboardRows(value:string):string[][] {
  const text = value.replace(/\r\n?/g,'\n');
  const rows:string[][] = [[]];
  let item = '', quoted = false;
  for (let i=0;i<text.length;i++) {
    const ch = text[i];
    if (quoted && ch === '"') {
      if (text[i+1] === '"') { i++; item+='"'; }
      else quoted=false;
    } else if (!quoted && ch === '"' && !item) quoted=true;
    else if (!quoted && (ch === '\t' || ch === '\n')) {
      rows[rows.length-1].push(item);
      item='';
      if (ch === '\n' && i===text.length-1) return rows;
      if (ch === '\n') rows.push([]);
    } else item += ch;
  }
  if (quoted) throw new Error('The copied cells contain an unmatched quotation mark. Copy the range again.');
  rows[rows.length-1].push(item);
  return rows;
}

export type Cell = {r:number;c:number};
export function copyRange(sheet:Sheet, a:Cell,b:Cell) {
  const cols = visibleColumns(sheet).slice(Math.min(a.c,b.c),Math.max(a.c,b.c)+1);
  return sheet.lines.slice(Math.min(a.r,b.r),Math.max(a.r,b.r)+1)
    .map(row=>cols.map(col=>{
      const value=row.cells[sheet.columns.indexOf(col)];
      return /[\n\t"]/.test(value) ? '"' + value.replace(/"/g,'""') + '"' : value;
    }).join('\t')).join('\r\n');
}

export function pasteRange(sheet:Sheet, at:Cell, data:string[][], canEdit:(r:number,c:number)=>boolean) {
  const count = data.reduce((max,row)=>Math.max(max,row.length),0);
  const rowEnd=at.r+data.length, colEnd=at.c+count;
  const extra = colEnd-visibleColumns(sheet).length;
  if (rowEnd>249 || sheet.columns.length+extra>63) throw new Error('The pasted area exceeds 249 sample rows or 63 Word columns.');
  data.forEach((row,i)=>row.forEach((value,j)=>{
    if (!canEdit(at.r+i,at.c+j)) throw new Error('The pasted range includes protected cells. Choose a smaller area.');
    if (value.length>20000) throw new Error('A pasted cell exceeds 20,000 characters.');
  }));
  for (let k=0;k<extra;k++) {
    sheet=addColumn(sheet,nextHeading(sheet));
  }
  while (sheet.lines.length<rowEnd) sheet=addRow(sheet);
  const cols=visibleColumns(sheet).map(c=>sheet.columns.indexOf(c));
  const lines=sheet.lines.slice();
  data.forEach((values,i)=>{
    const row=lines[at.r+i], cells=row.cells.slice();
    values.forEach((v,j)=>{ cells[cols[at.c+j]]=v; });
    lines[at.r+i]={...row,cells};
  });
  return {...sheet,lines};
}
