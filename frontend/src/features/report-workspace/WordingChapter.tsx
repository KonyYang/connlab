import { useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import type { ChapterBlock, ReportChapter } from '../../api/reportChapters';
import { listWording, type WordingContext, type WordingTemplate } from '../../api/reportWording';
import { ActionBar, ActionButton, IconButton } from '../../components/common/Actions';
import { applyRange, changedRange, protectedMessage, wordingBody, type Body, type Edits } from './wordingBody';
import { WordingText } from './WordingText';
import { FindWording } from './FindPurpose';
import { composeWording, readablePurpose } from './purposeSearch';
import { PurposeSession, usePurposeField } from './purposeSession';
import { SaveWording, type TemplateDraft } from './SaveWording';
import './wordingChapter.css';

type Props = {
  chapter:ReportChapter; edits:Edits; projectId:string; outputId:string; revision:number;
  scoped?:WordingContext; needsPreview:boolean; checkBasis?:()=>void;
  applyEvidence?:(continuing:boolean)=>()=>void; restoreStoredEvidence?:()=>void;
  evidence?:(current:string,editable:boolean,apply:(value:string,pattern?:string)=>void)=>ReactNode;
  onChange:(edits:Edits)=>void; legacy:ReactNode; disabled:boolean; auto:boolean;
  renderFooter:(undoRestoresSaved:boolean)=>ReactNode;
};

type Selection = [number,number,HTMLTextAreaElement['selectionDirection']];
type Undo = {automatic?:boolean; templateReplacement?:true; before:Edits; after:Edits; message:string;
  selection?:Selection; restoreEvidence?:()=>void};

function withoutPreview({rendered,draft,draft_text,...template}:WordingTemplate) {
  return template;
}

function sameEdits(left:Edits, right:Edits) {
  // A reopened chapter loads the edit and Undo snapshots separately.
  return left === right || JSON.stringify(left) === JSON.stringify(right);
}

function isRecordedTemplateDraft(blocks:ChapterBlock[], saved:Body, edits:Edits, previews:unknown, exactReplacement=false) {
  const patternId = Object.values(edits).find(edit=>edit.pattern_id)?.pattern_id;
  if (!patternId || !previews || typeof previews !== 'object' || !Object.hasOwn(previews,patternId)) return false;
  const text = (previews as Record<string, unknown>)[patternId];
  if (typeof text !== 'string' || wordingBody(blocks,edits).text !== text) return false;
  // A verified current Undo can span an earlier change of paragraph anchors.
  if (exactReplacement) return true;
  const replay = applyRange(saved,{},changedRange(saved.text,text),patternId);
  return !!replay && sameEdits(edits,replay);
}

export function WordingChapter({chapter, edits, projectId, outputId, revision, onChange, legacy, disabled, auto, scoped, evidence, applyEvidence, restoreStoredEvidence, needsPreview, checkBasis, renderFooter}:Props) {
  const purpose = chapter.number === 1;
  const session = useContext(PurposeSession);
  const [draft,setDraft] = usePurposeField<TemplateDraft|undefined>('templateDraft',undefined);
  const [templateToEdit,setTemplateToEdit] = useState(draft?.target);
  const [saving,setSaving] = useState(!!draft);
  const [updated,setContext] = useState<WordingContext>();
  const reviewed = chapter.review?.status === 'current' || chapter.review?.status === 'stale';
  const context=useMemo(()=>{
    const current=scoped ?? updated ?? chapter.wording;
    if (!current) return;
    // A library edit refreshes templates, not a preview of a narrower scope.
    const templates=scoped && updated ? updated.templates.map(item=>{
      const matching=scoped.templates.find(entry=>entry.id===item.id && entry.text===item.text);
      return matching ?? withoutPreview(item);
    }) : current.templates;
    if (!needsPreview || purpose) return {...current,templates};
    // A changed result selection invalidates evidence values. Draft text can
    // still be prepared with product details while the preview is pending.
    const values=Object.fromEntries(Object.entries(current.draft_values ?? current.values)
      .filter(([key])=>key==='product' || key==='specification'));
    return {...current,values,draft_stale:true,draft_values:values,templates:templates.map(withoutPreview)};
  },[scoped,updated,chapter.wording,needsPreview,purpose]);
  const [error,setError] = useState('');
  const [notice,setNotice] = useState('');
  const [refreshError,setRefreshError] = useState('');
  const [loading,setLoading] = useState(false);
  const [savedChoice,setSavedChoice] = useState<{id:string;scope?:WordingContext}>();
  const selected = savedChoice && savedChoice.scope === scoped ? savedChoice.id : scoped?.selected_id;
  const trigger = useRef<HTMLButtonElement | null>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const restoreSelection = useRef<Selection | null>(null);
  useLayoutEffect(()=>{
    const field = editor.current;
    if (!field || !restoreSelection.current) return;
    field.focus({preventScroll:true});
    field.setSelectionRange(...restoreSelection.current);
    field.scrollIntoView?.({block:'nearest'});
    restoreSelection.current = null;
  },[edits]);
  const request = useRef(0);
  useEffect(()=>()=>{request.current++;},[]);
  // Legacy drafts may still have internal tokens. Translate each paragraph before
  // computing offsets so edits and soft breaks still refer to the correct Word block.
  const blocks = chapter.blocks.map(block=>block.kind==='paragraph' && block.editable ?
    {...block,text:readablePurpose(block.text)} : block);
  const body = wordingBody(blocks, edits);
  const original = wordingBody(blocks,{});
  const editable = body.parts.find(part=>part.block.kind === 'paragraph' && part.block.editable);
  // Some Word layouts lock the paragraph mark but allow replacing the text in place.
  const inPlaceOnly = !purpose && body.parts.length === 1 && !!editable && body.protected;
  const label = chapter.number === 1 ? 'Purpose' : 'Conclusions';
  const [storedUndo,setUndo] = usePurposeField<Undo|undefined>('wordingUndo',()=>{
    if (!context || !editable || body.protected || reviewed) return;
    const source = context.templates.find(item=>item.id === context.selected_id);
    const message = 'Draft from '+(source?.name || 'project information')+'.';
    if (auto) {
      const id = editable.block.id;
      // The underlying Word file still contains the original placeholder.
      // Persist dismissal as an explicit edit even if the text is unchanged.
      return {automatic:true,before:{[id]:{id,text:editable.block.kind === 'paragraph' ? editable.block.text : ''}},after:edits,message};
    }
    if (context.origin !== 'system' || context.previous == null || Object.keys(edits).length ||
      context.previous === body.text) return;
    const before = applyRange(body,edits,changedRange(body.text,context.previous));
    return before ? {before,after:edits,message} : undefined;
  });
  const exactUndo = !!storedUndo && sameEdits(storedUndo.after,edits);
  const templateUndo = exactUndo && storedUndo && !storedUndo.automatic &&
    (storedUndo.templateReplacement || Object.values(storedUndo.after).some(edit=>edit.pattern_id))
    ? storedUndo : undefined;
  // Older drafts kept only the preceding edit. Recover a saved baseline only
  // when replaying a recorded full-chapter template explains that entire edit.
  const undo = purpose && templateUndo && !templateUndo.templateReplacement &&
    isRecordedTemplateDraft(blocks,original,templateUndo.before,session?.fields.appliedPreview)
    ? {...templateUndo,before:{},selection:undefined} : storedUndo;

  async function refresh() {
    const token = ++request.current;
    setLoading(true); setRefreshError('');
    try {
      const next = await listWording(projectId,chapter.number!,outputId,revision);
      if (token === request.current) setContext(next);
    } catch (cause) {
      if (token === request.current) setRefreshError(cause instanceof Error ? cause.message : 'Refresh the template list.');
    } finally { if (token === request.current) setLoading(false); }
  }
  function close() {
    setSaving(false); setError(''); setSavedChoice(undefined); setDraft(undefined); setTemplateToEdit(undefined);
  }
  function open(target:HTMLButtonElement,template?:WordingTemplate) {
    trigger.current = target;
    setTemplateToEdit(template);
    setSaving(true); setError(''); setNotice(''); setSavedChoice(undefined); setDraft(undefined);
  }
  function apply(value:string, patternId:string|undefined, message:string) {
    if (!editable || (body.protected && !inPlaceOnly)) return false;
    const change = changedRange(body.text,value);
    const next = applyRange(body,edits,change,patternId);
    if (!next) { setError(protectedMessage); return false; }
    const field = editor.current;
    const selection:Selection|undefined = field
      ? [field.selectionStart,field.selectionEnd,field.selectionDirection] : undefined;
    const caret = value.length;
    restoreSelection.current = [caret,caret,'none'];
    // Changing the preview keeps the trial open. Editing the body starts a new baseline.
    const trial = templateUndo ? undo : undefined;
    const replacement:Undo = {
      before:trial?.before ?? edits, after:next, message,
      selection:trial ? trial.selection : selection,
      templateReplacement:true,
      restoreEvidence:applyEvidence?.(!!trial),
    };
    setUndo(trial && sameEdits(replacement.before,next) ? undefined : replacement);
    onChange(next); close();
    return true;
  }
  if (!body.parts.length) return <><p>No paragraphs or tables found in this chapter.</p>{renderFooter(false)}</>;
  const saveTemplate = <ActionButton icon="save" aria-expanded={saving} aria-haspopup="dialog"
    onClick={event=>open(event.currentTarget)}>Save as template</ActionButton>;
  const canUndo = undo && (undo.after === edits || body.text === wordingBody(blocks,undo.after).text);
  const visibleUndo = canUndo && !saving ? undo : undefined;
  const undoRestoresSaved = exactUndo && !!visibleUndo && !Object.keys(visibleUndo.before).length;
  const undoNotice = visibleUndo && <div className="wording-row wording-success" role="status">
    {visibleUndo.message}<ActionButton icon="undo" variant="quiet" size="compact" onClick={()=>{
      restoreSelection.current = visibleUndo.selection ?? [0,0,'none'];
      if (visibleUndo.templateReplacement) (visibleUndo.restoreEvidence ?? restoreStoredEvidence)?.();
      onChange(visibleUndo.before); setUndo(undefined); setNotice(''); setError('');
    }}>Undo</ActionButton>
  </div>;
  // Re-saving an unchanged application must keep its original variable boundaries
  // and conditions, even when this project's test item sounds like another scenario.
  function appliedTemplate() {
    if (!context || templateToEdit) return;
    const id = Object.values(edits).find(edit=>edit.pattern_id)?.pattern_id ?? context.selected_id;
    const item = id && context.templates.find(option=>option.id===id && option.chapter===chapter.number);
    if (!item) return;
    if (composeWording(item,context,{}).text === body.reusable) return item;
    // Manual preview entries belong to the report. Reuse the recorded application
    // only while its whole text and template identity still match the draft.
    if (body.text === body.reusable && isRecordedTemplateDraft(
      blocks,original,edits,session?.fields.appliedPreview,templateUndo?.templateReplacement)) return item;
  }
  const editorContent = <div className="wording-chapter">
    <ActionBar label={label+' text'} className="purpose-editor-actions">
      <div className="purpose-editor-heading">
        <strong>{label} text</strong>
        {undoNotice}
      </div>
      {context && editable && saveTemplate}
    </ActionBar>
    <WordingText purpose ref={editor} aria-label={label} text={body.text} readOnly={!editable} onEdit={change=>{
      const next = applyRange(body, edits, change);
      if (!next) { setError(protectedMessage); return; }
      if ((auto || context?.origin === 'blank') && !Object.keys(next).length && editable?.block.kind === 'paragraph') {
        next[editable.block.id] = {id:editable.block.id,text:editable.block.text};
      }
      setError(''); setNotice(''); if (!purpose) setUndo(undefined);
      if (saving) close();
      onChange(next);
    }}/>
    {error && <p role="alert">{error}</p>}
    {context?.reason && chapter.number === 1 && <div className="wording-row wording-warning">
      <p>{context.reason}</p>
      {context.basis_review && checkBasis && <ActionButton icon="reports" size="compact"
        disabled={disabled || !!Object.keys(edits).length} onClick={checkBasis}>Check test basis</ActionButton>}
    </div>}
    {context && saving && <SaveWording chapter={chapter.number!} projectId={projectId}
      text={body.reusable} context={context} close={close}
      draft={draft} onDraft={setDraft} target={templateToEdit} applied={appliedTemplate()}
      returnFocusTarget={trigger.current} saved={(message,saved)=>{
        close();setNotice(message);
        if (templateToEdit || saved.reused) setSavedChoice({id:saved.id,scope:scoped});
        void refresh();
      }}/>}
    {refreshError && <div role="alert">{refreshError}
      <ActionButton icon="refresh" size="compact" onClick={()=>void refresh()}>Reload templates</ActionButton>
    </div>}
    {notice && <div role="status" className="wording-row wording-success">{notice}
      <IconButton label="Dismiss template notice" variant="quiet" icon="close" onClick={()=>setNotice('')}/></div>}
    {context && editable && <FindWording chapter={purpose ? 1 : 2} context={context} current={body.text}
      selected={selected} disabled={disabled} apply={apply} protectedBody={body.protected} inPlaceOnly={inPlaceOnly}
      projectId={projectId} edit={(item,target)=>open(target,item)} refresh={refresh} libraryBusy={loading || saving}/>}
    {editable && !context && legacy}
    {evidence?.(body.text,!!editable && !body.protected,(value,pattern)=>apply(value,pattern,'Applied the reviewed wording.'))}
  </div>;
  return <>{editorContent}{renderFooter(undoRestoresSaved)}</>;
}
