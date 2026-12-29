import type {ReportChapter} from '../../api/reportChapters';
import type {ReportDrafts,Drafts,Draft} from './reportDrafts';

const paragraphSelector='.report-word-chapter .report-chapter-paragraph textarea, .report-word-chapter textarea.wording-text';

export type ContinuedText={
  field:HTMLTextAreaElement;
  key:string;
  before:Draft;
  waitForInput:()=>Promise<void> | undefined;
  release:()=>void;
};

// Composing a character can outlive the network request. Keep the native
// editing control until the browser has published its final input event.
function pendingComposition(field:HTMLTextAreaElement) {
  let pending:Promise<void>|undefined,resolve:(()=>void)|undefined;
  function start() {
    if (!pending) pending=new Promise<void>(finish=>{resolve=finish;});
  }
  function finish() {
    const done=resolve;
    if (!done) return;
    pending=undefined;
    resolve=undefined;
    window.setTimeout(done,0);
  }
  field.addEventListener('compositionstart',start);
  field.addEventListener('compositionend',finish);
  field.addEventListener('blur',finish);
  return {waitForInput:()=>pending,release:()=>{
    finish();
    field.removeEventListener('compositionstart',start);
    field.removeEventListener('compositionend',finish);
    field.removeEventListener('blur',finish);
  }};
}

// Structural edits, the equipment grid and open import tools have their
// own recovery formats. Never replace an active control in those editors.
export function backgroundTarget(drafts:ReportDrafts,root:Element|null):ContinuedText|'idle'|undefined {
  const field=document.activeElement;
  if (!field || !root?.contains(field) ||
      !field.matches('input:not([type=checkbox],[type=radio]),textarea,select,[contenteditable=true]')) return 'idle';
  if (!(field instanceof HTMLTextAreaElement) || !field.matches(paragraphSelector)) return;
  const id=field.closest<HTMLElement>('.report-word-chapter')?.dataset.chapterId;
  if (!id) return;
  const key='chapter:'+id;
  const before=drafts.entries[key];
  if (!before || before.chapter!==id || before.photoPlan || before.photos.length || before.table ||
      before.methodCells.length || before.missingPhotos.length || before.initial || before.invalid ||
      !Object.values(before.edits).every(edit=>edit.text!==undefined && !edit.paragraphs && !edit.table_after)) return;
  return {key,field,before,...pendingComposition(field)};
}

export function sameTypingScope(target:ContinuedText,captured:Drafts,latest:Drafts) {
  const {key,before}=target;
  // The active paragraph can change while a second chapter or photo is
  // being installed. Any other change still needs its own verified handoff.
  if (captured[key]!==before) return false;
  for (const id of new Set([...Object.keys(captured),...Object.keys(latest)])) {
    if (id!==key && captured[id]!==latest[id]) return false;
  }
  const now=latest[key];
  return !now || (now.chapter===before.chapter && !now.photoPlan && !now.photos.length &&
    !now.methodCells.length && !now.table && !now.missingPhotos.length && !now.initial && !now.invalid);
}

// A second keystroke belongs to the next draft. The verified response only
// clears edits actually captured by the first request. A user can also undo
// back to the pre-request value while the first version is in flight.
export function continueTyping(target:ContinuedText,captured:Drafts,latest:Drafts,chapters:ReportChapter[],remaining:Drafts) {
  if (!sameTypingScope(target,captured,latest)) return;
  const {key,before}=target;
  const now=latest[key];
  const previous=chapters.find(chapter=>chapter.id===before.chapter);
  if (!previous) return;
  const edits={...remaining[key]?.edits};
  for (const [id,prior] of Object.entries(before.edits)) {
    if (now?.edits[id]===prior) continue;
    const block=previous.blocks.find(candidate=>candidate.id===id);
    if (block?.kind!=='paragraph' || !block.editable) return;
    if (!now?.edits[id]) {
      if (edits[id]) delete edits[id];
      else edits[id]={id,text:block.text};
    }
  }
  for (const [id,edit] of Object.entries(now?.edits ?? {})) {
    if (edit!==before.edits[id]) {
      if (edit.text===undefined || edit.table_after) return;
      edits[id]=edit;
    }
  }
  const result={...remaining};
  if (Object.keys(edits).length) result[key]={...now ?? before,edits};
  else delete result[key];
  return result;
}

export function resumeText({field}:ContinuedText) {
  if (document.activeElement!==field) return;
  const root=field.closest('.report-editor');
  const {selectionStart,selectionEnd,selectionDirection,value,scrollTop}=field;
  const label=field.getAttribute('aria-label');
  const viewport=field.closest('.report-editor-detail');
  const y=viewport?.scrollTop;
  return ()=>{
    if (!root?.isConnected || root.closest('[hidden]') ||
        (document.activeElement!==field && document.activeElement!==document.body)) return;
    const fields=Array.from(root.querySelectorAll<HTMLTextAreaElement>(paragraphSelector))
      .filter(item=>item.getAttribute('aria-label')===label && item.value===value);
    if (fields.length!==1 || fields[0].matches(':disabled')) return;
    const next=fields[0];
    next.focus({preventScroll:true});
    next.setSelectionRange(selectionStart,selectionEnd,selectionDirection);
    next.scrollTop=scrollTop;
    if (y!==undefined && viewport?.isConnected) viewport.scrollTop=y;
  };
}
