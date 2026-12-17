import type { ChapterBlock, ChapterEdit, ReportChapter } from '../../api/reportChapters';

export type Edits = Record<string, ChapterEdit>;

// A template uses LF between paragraphs, and a Unicode line separator for a
// Word soft break. Both occupy one UTF-16 position in a native textarea.
export const softBreak = '\u2028';
export const displayText = (text:string) => text.replaceAll(softBreak, '\n');

type Segment = {block:ChapterBlock; start:number; end:number; text:string};
export function wordingBody(blocks:ChapterBlock[], edits:Edits) {
  const parts: Segment[] = [];
  let start = 0;
  let table = 0;
  for (const block of blocks) {
    const edit = edits[block.id];
    const lines = block.kind === 'table' ? ['[Table ' + (++table) + ']']
      : !block.editable && !block.text && !block.layout_spacer ? ['[Protected Word object]']
      : edit?.paragraphs ?? [edit?.text ?? block.text];
    for (const value of lines) {
      const text = value.replaceAll('\n', softBreak);
      parts.push({block, start, end:start+text.length, text});
      start += text.length+1;
    }
  }
  return {
    parts,
    text:parts.map(part=>part.text).join('\n'),
    reusable:parts.filter(({block})=>block.kind === 'paragraph' && (block.editable || block.text.trim()))
      .map(part=>part.text).join('\n'),
    protected:parts.some(({block})=>block.kind !== 'paragraph' || !block.editable || block.structural_editable === false),
  };
}

export type Body = ReturnType<typeof wordingBody>;

// Locate the native input using its caret. A common-prefix-only diff would
// remove the wrong Word block when adjacent paragraphs contain identical text.
export function changedRange(before:string, after:string, caret = after.length) {
  let start = 0, end = before.length, tail = after.length;
  while (start < Math.min(caret, before.length, after.length) && before[start] === after[start]) start++;
  while (end > start && tail > start && before[end-1] === after[tail-1]) { end--; tail--; }
  return {start, end, inserted: after.slice(start, tail)};
}

export function typedRange(encoded:string, value:string, caret:number, soft:boolean) {
  const change = changedRange(displayText(encoded), value, caret);
  const inserted = change.inserted.replaceAll('\v',softBreak).replaceAll('\u2029','\n');
  return {...change, inserted:soft && inserted === '\n' ? softBreak : inserted};
}

export const protectedMessage = 'This change crosses protected Word content. Edit ordinary text on one side at a time.';

export function initialWording(chapter:ReportChapter) {
  if (chapter.review?.status === 'current' || chapter.review?.status === 'stale') return;
  if (chapter.number === 2 && chapter.result_issues?.length) return;
  const source = chapter.wording;
  if (!source?.suggestion || source.draft_stale || source.reason || !['blank','placeholder','system'].includes(source.origin)) return;
  const original = wordingBody(chapter.blocks,{});
  if (original.protected || original.text === source.suggestion) return;
  return applyRange(original,{},changedRange(original.text,source.suggestion),source.selected_id) ?? undefined;
}

export function applyRange(body:Body, edits:Edits, change:ReturnType<typeof changedRange>, pattern?:string):Edits | null {
  const {parts} = body;
  const {start, end, inserted} = change;
  const first = parts.findIndex(part=>part.end >= start);
  const last = parts.findIndex(part=>part.end >= end);
  if (first < 0 || last < 0) return null;
  const affected = parts.slice(first,last+1);
  const left = parts[first], right = parts[last];
  const values = (body.text.slice(left.start,start)+inserted+body.text.slice(end,right.end)).split('\n');
  if (affected.some(({block})=>block.kind !== 'paragraph' || !block.editable ||
    (block.structural_editable === false && (affected.length > 1 || values.length > 1)) ||
    (edits[block.id]?.table_after && (values.length > 1 || affected.length > 1)))) return null;

  // Keep an untouched trailing paragraph attached to its own Word anchor
  // when the deletion includes the previous paragraph's paragraph mark.
  const keepRight = first !== last && end === right.start && start === left.start && !inserted;
  const replacement = values.map((text,i) => {
    const anchor = keepRight || (i > 0 && i === values.length-1) ? right : affected[Math.min(i,affected.length-1)];
    return {block:anchor.block, text};
  });
  const lines = new Map(affected.map(part=>[part.block.id, [] as string[]]));
  for (const {block,text} of [...parts.slice(0,first), ...replacement, ...parts.slice(last+1)]) {
    lines.get(block.id)?.push(displayText(text));
  }
  const result = {...edits};
  for (const {block} of affected) {
    if (block.kind !== 'paragraph') continue;
    const id = block.id, paragraphs = lines.get(id)!;
    const {text:_text,paragraphs:_lines,pattern_id:previousId,...rest} = edits[id] ?? {id};
    const entry:ChapterEdit = {...rest};
    if (paragraphs.length !== 1 || paragraphs[0] !== block.text) {
      entry.text = paragraphs.join('\n');
      if (paragraphs.length !== 1) entry.paragraphs = paragraphs;
    }
    if (entry.table_after && previousId) entry.pattern_id = previousId;
    else if (id === replacement[0].block.id && pattern && entry.text !== undefined) entry.pattern_id = pattern;
    if (Object.keys(entry).length === 1) delete result[id];
    else result[id] = entry;
  }
  return result;
}
