import { useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import type { ChapterBlock, ReportChapter } from '../../api/reportChapters';
import { listWording, type WordingContext, type WordingTemplate } from '../../api/reportWording';
import { ActionBar, ActionButton, IconButton } from '../../components/common/Actions';
import { applyRange, changedRange, protectedMessage, wordingBody, type Body, type Edits } from './wordingBody';
import { WordingText } from './WordingText';
import { FindPurpose } from './FindPurpose';
import { composePurpose, readablePurpose } from './purposeSearch';
import { UseWording } from './UseWording';
import { PurposeSession, usePurposeField } from './purposeSession';
import { SaveWording, type TemplateDraft } from './SaveWording';
import { WordingManager } from './WordingManager';
import './wordingChapter.css';

type Props = {
  chapter:ReportChapter; edits:Edits; projectId:string; outputId:string; revision:number;
  scoped?:WordingContext; needsPreview:boolean; checkBasis?:()=>void;
  applyEvidence?:()=>()=>void;
  evidence?:(current:string,editable:boolean,apply:(value:string,pattern?:string)=>void)=>ReactNode;
  onChange:(edits:Edits)=>void; legacy:ReactNode; disabled:boolean; auto:boolean;
  renderFooter:(undoRestoresSaved:boolean)=>ReactNode;
};

type Selection = [number,number,HTMLTextAreaElement['selectionDirection']];
type Undo = {automatic?:boolean; templateReplacement?:true; before:Edits; after:Edits; message:string;
  selection?:Selection; restoreEvidence?:()=>void; generatedPrefix?:string};
type Panel = 'save'|'use'|'manage';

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

export function WordingChapter({chapter, edits, projectId, outputId, revision, onChange, legacy, disabled, auto, scoped, evidence, applyEvidence, needsPreview, checkBasis, renderFooter}:Props) {
  const purpose = chapter.number === 1;
  const session = useContext(PurposeSession);
  const [draft,setDraft] = usePurposeField<TemplateDraft|undefined>('templateDraft',undefined);
  const [templateToEdit,setTemplateToEdit] = useState(draft?.target);
  const [panel,setPanel] = useState<Panel|undefined>(draft ? 'save' : undefined);
  const [updated,setContext] = useState<WordingContext>();
  const supplied = scoped ?? updated ?? chapter.wording;
  // Review status takes precedence over the original generator provenance.
  const reviewed = chapter.review?.status === 'current' || chapter.review?.status === 'stale';
  const context:WordingContext|undefined = reviewed && supplied && supplied.origin !== 'delivered'
    ? {...supplied,origin:'confirmed'} : supplied;
  const [error,setError] = useState('');
  const [notice,setNotice] = useState('');
  const [refreshError,setRefreshError] = useState('');
  const [loading,setLoading] = useState(false);
  const [selected,setSelected] = useState<string>();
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
  const blocks = purpose ? chapter.blocks.map(block=>block.kind==='paragraph' && block.editable ?
    {...block,text:readablePurpose(block.text)} : block) : chapter.blocks;
  const body = wordingBody(blocks, edits);
  const original = wordingBody(blocks,{});
  const editable = body.parts.find(part=>part.block.kind === 'paragraph' && part.block.editable);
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
  const exactPurposeUndo = purpose && !!storedUndo && sameEdits(storedUndo.after,edits);
  const templateUndo = exactPurposeUndo && storedUndo && !storedUndo.automatic &&
    (storedUndo.templateReplacement || Object.values(storedUndo.after).some(edit=>edit.pattern_id))
    ? storedUndo : undefined;
  // Older drafts kept only the preceding edit. Recover a saved baseline only
  // when replaying a recorded full-chapter template explains that entire edit.
  const undo = templateUndo && !templateUndo.templateReplacement &&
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
    setPanel(undefined); setError(''); setSelected(undefined); setDraft(undefined); setTemplateToEdit(undefined);
    if (!purpose) trigger.current?.focus();
  }
  function open(next:Panel,target:HTMLButtonElement) {
    trigger.current = target;
    setTemplateToEdit(undefined);
    setPanel(panel === next ? undefined : next); setError(''); setNotice(''); setSelected(undefined); setDraft(undefined);
  }
  function editTemplate(template:WordingTemplate,target:HTMLButtonElement) {
    open('save',target);
    setTemplateToEdit(template);
  }
  function selectTemplate(id?:string) {
    setDraft(undefined);
    setSelected(id);
    setPanel(purpose ? undefined : 'use');
  }
  function apply(value:string, patternId:string|undefined, message:string, generatedPrefix?:string) {
    if (!editable || (purpose && body.protected)) return false;
    const change = body.protected && value.endsWith('\n'+body.text)
      ? {start:editable.start,end:editable.start,inserted:value.slice(0,-body.text.length)}
      : changedRange(body.text,value);
    const next = applyRange(body,edits,change,patternId);
    if (!next) { setError(protectedMessage); return false; }
    const field = editor.current;
    const selection:Selection|undefined = field
      ? [field.selectionStart,field.selectionEnd,field.selectionDirection] : undefined;
    const caret = generatedPrefix?.length ?? (purpose ? value.length : change.start+change.inserted.length);
    restoreSelection.current = [caret,caret,'none'];
    const trial = templateUndo ? undo : undefined;
    const replacement:Undo = {
      before:trial?.before ?? edits, after:next, message,
      selection:trial ? trial.selection : selection,
      templateReplacement:purpose ? true : undefined,
      generatedPrefix, restoreEvidence:applyEvidence?.(),
    };
    setUndo(trial && sameEdits(replacement.before,next) ? undefined : replacement);
    onChange(next); close();
    return true;
  }
  if (!body.parts.length) return <><p>No paragraphs or tables found in this chapter.</p>{renderFooter(false)}</>;
  if (panel === 'manage') return <>
    <WordingManager projectId={projectId} chapter={chapter.number!}
      onClose={()=>{selectTemplate();if (purpose) void refresh();}} onChange={()=>void refresh()}
      onPreview={id=>{selectTemplate(id);void refresh();}}/>
    {renderFooter(false)}
  </>;
  const finding = purpose || panel === 'use';
  const saveTemplate = <ActionButton icon="save" aria-expanded={panel === 'save'} aria-haspopup={purpose ? 'dialog' : undefined}
    disabled={(!purpose && !body.reusable.trim()) || needsPreview}
    onClick={event=>open('save',event.currentTarget)}>Save as template</ActionButton>;
  const canUndo = undo && (undo.after === edits || (purpose && body.text === wordingBody(blocks,undo.after).text));
  const generated = purpose && canUndo && undo?.automatic;
  const picker = context && !needsPreview && editable && finding && (purpose || (!refreshError && !loading)) ? {
    current:body.text, original:generated ? body.text : original.text,
    context:generated ? {...context,origin:'system' as const} : context,
    generatedPrefix:canUndo ? undo?.generatedPrefix : undefined, protectedBody:body.protected,
    selected, disabled, apply, manage:()=>setPanel('manage'), close,
  } : undefined;
  const visibleUndo = canUndo && !panel ? undo : undefined;
  const undoRestoresSaved = exactPurposeUndo && !!visibleUndo && !Object.keys(visibleUndo.before).length;
  const undoNotice = visibleUndo && <div className="wording-row wording-success" role="status">
    {visibleUndo.message}<ActionButton icon="undo" variant="quiet" size="compact" onClick={()=>{
      restoreSelection.current = visibleUndo.selection ?? [0,0,'none'];
      visibleUndo.restoreEvidence?.();
      onChange(visibleUndo.before); setUndo(undefined); setNotice(''); setError('');
    }}>Undo</ActionButton>
  </div>;
  // Re-saving an unchanged application must keep its original variable boundaries
  // and conditions, even when this project's test item sounds like another scenario.
  function appliedTemplate() {
    if (!purpose || !context || templateToEdit) return;
    const id = Object.values(edits).find(edit=>edit.pattern_id)?.pattern_id ?? context.selected_id;
    const item = id && context.templates.find(option=>option.id===id);
    if (!item) return;
    if (composePurpose(item,context,{}).text === body.reusable) return item;
    // Manual preview entries belong to the report. Reuse the recorded application
    // only while its whole text and template identity still match the draft.
    if (body.text === body.reusable && isRecordedTemplateDraft(
      blocks,original,edits,session?.fields.appliedPreview,templateUndo?.templateReplacement)) return item;
  }
  const editorContent = <div className="wording-chapter">
    {context && editable && !purpose && <ActionBar label={label+' wording'}>
      <ActionButton icon="library" disabled={needsPreview} aria-expanded={panel === 'use'}
        onClick={event=>open('use',event.currentTarget)}>Use template</ActionButton>
      {saveTemplate}
    </ActionBar>}
    {purpose && <ActionBar label="Purpose text" className="purpose-editor-actions">
      <div className="purpose-editor-heading">
        <strong>Purpose text</strong>
        {undoNotice}
      </div>
      {context && editable && saveTemplate}
    </ActionBar>}
    <WordingText purpose={purpose} ref={editor} aria-label={label} text={body.text} readOnly={!editable} onEdit={change=>{
      const next = applyRange(body, edits, change);
      if (!next) { setError(protectedMessage); return; }
      if ((auto || context?.origin === 'blank') && !Object.keys(next).length && editable?.block.kind === 'paragraph') {
        next[editable.block.id] = {id:editable.block.id,text:editable.block.text};
      }
      setError(''); setNotice(''); if (!purpose) setUndo(undefined);
      if (panel === 'save') {setPanel(undefined);setDraft(undefined);}
      onChange(next);
    }}/>
    {error && <p role="alert">{error}</p>}
    {context?.reason && chapter.number === 1 && <div className="wording-row wording-warning">
      <p>{context.reason}</p>
      {context.basis_review && checkBasis && <ActionButton icon="reports" size="compact"
        disabled={disabled || !!Object.keys(edits).length} onClick={checkBasis}>Check test basis</ActionButton>}
    </div>}
    {context && !needsPreview && panel === 'save' && <SaveWording chapter={chapter.number!} projectId={projectId}
      text={body.reusable} context={context} close={close}
      draft={draft} onDraft={purpose ? setDraft : undefined} target={templateToEdit} applied={appliedTemplate()}
      returnFocusTarget={trigger.current} useExisting={selectTemplate} saved={(message,saved)=>{
        close();setNotice(message);
        if (purpose && (templateToEdit || saved.reused)) setSelected(saved.id);
        void refresh();
      }}/>}
    {refreshError && <div role="alert">{refreshError}
      <ActionButton icon="refresh" size="compact" onClick={()=>void refresh()}>Reload templates</ActionButton>
    </div>}
    {notice && <div role="status" className="wording-row wording-success">{notice}
      <IconButton label="Dismiss template notice" variant="quiet" icon="close" onClick={()=>setNotice('')}/></div>}
    {!purpose && undoNotice}

    {!purpose && finding && loading && <p role="status">Loading templates…</p>}
    {picker &&
      (purpose ? <FindPurpose {...picker} projectId={projectId} edit={editTemplate} refresh={refresh}
        libraryBusy={loading || panel === 'save'}/> :
        <UseWording {...picker}/>)}
    {editable && (!context || (finding && panel !== 'save')) && legacy}
    {evidence?.(body.text,!!editable && !body.protected,(value,pattern)=>apply(value,pattern,'Applied the reviewed wording.'))}
  </div>;
  return <>{editorContent}{renderFooter(undoRestoresSaved)}</>;
}
