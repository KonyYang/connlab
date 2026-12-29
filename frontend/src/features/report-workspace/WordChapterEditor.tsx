import { inlinePurposeField, purposeNeedsAmbientConfirmation, readablePurpose } from './purposeSearch';
import { PurposeSession, purposeSessionKey, usePurposeSession } from './purposeSession';
import { ChapterFacts } from './ChapterFacts';
import { WordingChapter } from './WordingChapter';
import { stepKey } from './ConclusionEvidence';
import { displayText, initialWording } from './wordingBody';
import { isMethodTable, MethodTable, methodSources, type MethodCell } from './MethodTable';
import {clearPending,keepPending,readPending,type PendingChapter} from './pendingChapter';
import { useLayoutEffect, useImperativeHandle, useRef, useState, type Ref } from 'react';
import { saveSampleChapter, sampleForm, previewSampleChapter, type ReportAuthoringState, type SampleChapter, type SamplePhotoDraft } from '../../api/reportAuthoring';
import type {ReportDrafts} from './reportDrafts';
import { alignPhotoPlan, type PhotoPlan } from '../../api/sampleGallery';
import { sampleGridProblem, sampleRows } from './sampleGridModel';
import { receiptProblem } from './sampleReceipt';
import { ApiRequestError } from '../../api/client';
import { ReportNotes } from './ReportNotes';
import { SampleChapterFields } from './SampleChapterFields';
import { saveWordChapter, type ChapterEdit, type ChapterPattern } from '../../api/reportChapters';
import { PurposeWordingLibrary } from './PurposeWordingLibrary';
import { ChapterPatterns } from './ChapterPatterns';
import { WordHeaderFields } from './WordHeaderFields';
import {headerDateFeedback,headerTextPlan} from './wordHeaderValues';
import { UiIcon } from '../../components/common/UiIcon';

export type ChapterHandle = {discardPending:()=>void;save:()=>Promise<ReportAuthoringState|undefined>;
  previewSamples?:()=>ReturnType<typeof previewSampleChapter>};
type Props = { drafts?:ReportDrafts; saveRef?:Ref<ChapterHandle>; projectId: string; state: ReportAuthoringState; chapter: SampleChapter; disabled: boolean;
  onChanged: (state: ReportAuthoringState) => void; onDirtyChange?: (dirty: boolean,retained?:boolean) => void;
  beginOperation?: () => (() => void) | null; refreshHeaderSources?: () => Promise<boolean>;
  compareSamples?:()=>void; compareDisabled?:boolean; checkBasis?:()=>void; onFinderError?:(failed:boolean)=>void };

function CellEditor({ rows, flags, onChange }: { rows: string[][]; flags?: boolean[][];
  onChange: (rows: string[][]) => void }) {
  return <div style={{overflowX:'auto'}}><table><tbody>{rows.map((row,r) => <tr key={r}>{row.map((cell,c) =>
    <td key={c}>{flags && !flags[r][c] ? cell : <input aria-label={'Row ' + (r+1) + ', cell ' + (c+1)}
      value={cell} onChange={e => onChange(rows.map((line,i) => i === r ?
        line.map((value,j) => j === c ? e.target.value : value) : line))} />}</td>)}</tr>)}</tbody></table></div>;
}

function previousConditions(pending:PendingChapter|undefined,chapter:SampleChapter,state:ReportAuthoringState) {
  if (chapter.number!==2 || !chapter.wording || chapter.wording.draft_stale || !pending?.scope?.length) return;
  const {scope,details}=pending;
  const steps=new Set(state.context.steps.map(stepKey));
  const keys=new Set(scope.map(stepKey));
  if (keys.size!==scope.length || scope.some(step=>!steps.has(stepKey(step)))) return;
  if (details?.kind==='measurement' && !chapter.wording.coverage?.rows.some(row=>
    keys.has(stepKey(row)) && details.result_id && row.applied_result_ids.includes(details.result_id))) return;
  return {scope,details};
}

function ChapterContents({ drafts, projectId, state, chapter, disabled, onChanged, beginOperation, onDirtyChange, saveRef, refreshHeaderSources, compareSamples, compareDisabled, checkBasis, onFinderError }: Props) {
  const output = state.outputs.at(-1);
  const preparing = state.live?.status === 'preparing';
  const purposeKey = (chapter.number===1 || chapter.number===2) && chapter.wording && output
    ? purposeSessionKey(projectId,output,state.revision,chapter.id) : undefined;
  const {session,failed} = usePurposeSession(purposeKey);
  useLayoutEffect(()=>{
    onFinderError?.(failed);
    return ()=>onFinderError?.(false);
  },[failed,onFinderError]);
  const [restored] = useState(() => {
    const entry=drafts ? drafts.chapter(chapter.id) : preparing || purposeKey ? readPending(projectId,output?.output_id,state.revision) : undefined;
    if (!entry || entry.photoGroup || entry.revision!==state.revision || entry.output!==output?.output_id || entry.chapter!==chapter.id ||
      !!entry.liveWord===preparing || (entry.purposeKey && entry.purposeKey!==purposeKey)) return;
    return entry;
  });
  const snapshot=useRef(restored && 'token' in restored ? restored.token as string : undefined);
  function discardPending() {
    try {clearPending(projectId,snapshot.current);snapshot.current=undefined;}
    catch {setStorageError(true);}
  }
  const [missingPhotos,setMissingPhotos]=useState(restored?.missingPhotos ?? []);
  const [storageError,setStorageError]=useState(false);
  const choices = chapter.blocks;
  const singleBlock = choices.length === 1;
  const [methodCells,setMethodCells] = useState<MethodCell[]>(restored?.methodCells ?? []);
  const [targetId, setTargetId] = useState(() => restored?.targetId || choices.find(block =>
    chapter.number === 5 && block.kind === 'table' && block.editable && isMethodTable(block))?.id || choices.find(b => b.editable)?.id || choices[0]?.id || '');
  const [automatic] = useState(()=>{
    if (restored) return restored.automaticPurpose ? restored.edits : undefined;
    if (state.live?.imported_revision) return;
    if (chapter.number===1 && purposeNeedsAmbientConfirmation(chapter.wording)) return;
    if (!disabled && (chapter.number===1 || chapter.number===2)) return initialWording(chapter);
  });
  const [edits, setEdits] = useState<Record<string, ChapterEdit>>(restored?.edits ?? automatic ?? {});
  const [photos, setPhotos] = useState<SamplePhotoDraft[]>(restored?.photos ?? []);
  const [photoPlan, setPhotoPlan] = useState<PhotoPlan|undefined>(restored?.photoPlan);
  const hasLocalFiles = photos.some(item=>item.photo instanceof File)
    || !!photoPlan?.groups.some(group=>group.photos.some(photo=>!!photo.file));
  // Draft editing never determines the release scope. Retain conditions that
  // came from this exact Word revision, including a narrower saved draft.
  const [previous,setPrevious] = useState(()=>previousConditions(restored,chapter,state));
  const evidence = previous ?? (chapter.review?.status==='current' ? chapter.review : chapter.wording);
  const scope = evidence?.scope ?? [];
  const details = evidence?.details;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [purposeChoice, setPurposeChoice] = useState('');
  const errorMessage = useRef<HTMLParagraphElement>(null);
  useLayoutEffect(()=>{
    if (chapter.number === 2 && error) errorMessage.current?.scrollIntoView?.({block:'center'});
  },[chapter.number,error]);
  const active = useRef(true);
  const dirtyCallback = useRef(onDirtyChange);
  dirtyCallback.current = onDirtyChange;
  const otherChanges = photos.length > 0 || !!photoPlan || missingPhotos.length > 0;
  const dirty = !!Object.keys(edits).length || otherChanges;
  useLayoutEffect(() => {
    if (drafts || (!preparing && !purposeKey) || !output) {dirtyCallback.current?.(dirty);return;}
    try {
      if (dirty) snapshot.current=keepPending(projectId,{purposeKey,liveWord:!preparing || undefined,
        automaticPurpose:purposeKey && automatic===edits ? true : undefined,revision:state.revision,output:output.output_id,chapter:chapter.id,title:chapter.title,targetId,
        edits,methodCells,photos,photoPlan,missingPhotos,...previous},snapshot.current);
      else discardPending();
      if (!dirty && purposeKey) dirtyCallback.current?.(false);
      else dirtyCallback.current?.(dirty,dirty && !hasLocalFiles && !failed);
      setStorageError(false);
    } catch { dirtyCallback.current?.(dirty);setStorageError(true); }
  },[preparing,purposeKey,failed,automatic,output,projectId,state.revision,chapter.id,chapter.title,targetId,dirty,edits,methodCells,photos,photoPlan,missingPhotos,previous,hasLocalFiles]);
  useLayoutEffect(() => { active.current = true; return () => { active.current = false; dirtyCallback.current?.(false); }; }, []);
  const isHeader = chapter.number === 0;
  const header=isHeader?chapter.header:undefined;
  const [editorReset,setEditorReset]=useState(0);
  const dateFeedback=header && headerDateFeedback(choices,edits);
  const textPlan=header && headerTextPlan(header,choices,edits);
  const headerBlocked=!!dateFeedback?.error || !!textPlan?.blocked;
  function discardUnavailable() {
    if (!textPlan) return;
    setEdits(previous=>{
      const next={...previous};
      for (const edit of textPlan.unavailable) delete next[edit.id];
      return next;
    });
    setError('');
  }
  const wording = chapter.number === 1 || chapter.number === 2;
  const isSample = chapter.number === 3;
  const earlierCustomerCopy = isHeader && !!state.customer_outputs?.length &&
    !state.customer_outputs.some(copy => copy.parent_output_id === output?.output_id);
  const target = choices.find(b => b.id === targetId);
  const draft = edits[targetId];
  const nextBlock = chapter.blocks[chapter.blocks.findIndex(b => b.id === targetId) + 1];
  const text = draft?.text ?? (target?.kind === 'paragraph' ? target.text : '');
  const purpose = chapter.purpose_suggestions?.find(option => option.label === purposeChoice);
  function edit(id: string, change: Partial<ChapterEdit>) {
    setNotice(''); setError('');
    setEdits(previous => {
      const merged = {...previous[id], id, ...change};
      const origin = chapter.blocks.find(b => b.id === id);
      if (origin?.kind === 'paragraph' && 'text' in change) {
        delete merged.paragraphs;
        if (merged.text === origin.text) delete merged.text;
      }
      if (origin?.kind === 'table' && JSON.stringify(merged.rows) === JSON.stringify(origin.rows)
        && (!merged.sample_grid || JSON.stringify(merged.sample_grid) === JSON.stringify(origin.sample_grid))) {
        delete merged.rows;
        delete merged.sample_grid;
      }
      const result = {...previous, [id]: merged};
      if (Object.keys(merged).length === 1) delete result[id];
      return result;
    });
  }
  function applyPattern(pattern: ChapterPattern) {
    if (!target || target.kind !== 'paragraph') return;
    if (chapter.number === 2 && chapter.wording) {
      if (!pattern.rows || !pattern.layout || draft?.paragraphs || draft?.table_after || nextBlock?.kind === 'table') {
        setError('Keep the current summary table and changes. Start a new summary only after a single paragraph.'); return;
      }
      edit(target.id,{pattern_id:pattern.id,table_after:pattern.rows,layout:pattern.layout});
      setNotice('The new summary table keeps your wording. Fill it with current project values.');
      return;
    }
    if (pattern.rows && pattern.layout) {
      if (nextBlock?.kind === 'table' && nextBlock.editable &&
          JSON.stringify(nextBlock.layout) === JSON.stringify(pattern.layout)) {
        edit(target.id, {text:pattern.text, pattern_id:pattern.id}); edit(nextBlock.id, {rows:pattern.rows, pattern_id:pattern.id});
        setNotice('Fill the existing summary table with this project’s values before saving.');
      } else {
        edit(target.id, {text:pattern.text, pattern_id:pattern.id, table_after:pattern.rows, layout:pattern.layout});
        setNotice('A new summary table will follow this paragraph. Fill the values before saving.');
      }
    } else edit(target.id, {text:pattern.text, pattern_id:pattern.id});
  }
  function currentPlan() {
    if (!photoPlan) return;
    const table = chapter.blocks.find(block => block.kind === 'table' && block.sample_grid);
    return alignPhotoPlan(photoPlan, table?.kind === 'table' ? sampleRows(table, edits[table.id]) : []);
  }
  function draftScope() {
    if (chapter.number===2 && chapter.wording && !chapter.wording.draft_stale && scope.length > 0 &&
        (details || scope.length !== state.context.steps.length)) return {scope, details};
  }
  useLayoutEffect(()=>{
    if (!drafts || !output) return;
    if (!dirty && !drafts.chapter(chapter.id)) return;
    drafts.update({purposeKey,liveWord:!preparing,
      automaticPurpose:purposeKey && automatic===edits ? true : undefined,revision:state.revision,
      output:output.output_id,chapter:chapter.id,title:chapter.title,targetId,
      edits,methodCells,photos,photoPlan,missingPhotos,...draftScope(),headerSource:header?.source_sha256,
      invalid:headerBlocked?'Check the marked header fields.':undefined},!dirty);
  },[drafts,dirty,edits,methodCells,photos,photoPlan,missingPhotos,previous,headerBlocked,header?.source_sha256,targetId]);
  useImperativeHandle(saveRef,()=>({save,discardPending:()=>{discardPending();session?.reset();},previewSamples:isSample && output ? async () => {
    if (missingPhotos.length) throw new Error('Check the missing photos before continuing.');
    const problem = sampleGridProblem(Object.values(edits)) || receiptProblem(Object.values(edits));
    if (problem) throw new Error(problem);
    return previewSampleChapter(projectId, output.output_id, state.revision, chapter.id, Object.values(edits), photos, currentPlan());
  } : undefined}));
  async function save() {
    if (!output || disabled || busy || headerBlocked) return;
    if (missingPhotos.length) {setError('Check the missing photos before continuing.');return;}
    const problem = sampleGridProblem(Object.values(edits)) || (isSample && receiptProblem(Object.values(edits)));
    if (problem) {setError(problem);return;}
    // This action saves drafts only. ReleaseConclusion checks the saved Word
    // against its delivery evidence in a separate metadata-only request.
    const release = beginOperation ? beginOperation() : () => undefined;
    if (!release) return;
    setBusy(true); setError('');
    try {
      const sources = methodSources(methodCells,edits);
      const keepScope = draftScope();
      const updated = photos.length || photoPlan
        ? await saveSampleChapter(projectId, output.output_id, state.revision, chapter.id, Object.values(edits), photos, currentPlan())
        : header ? await saveWordChapter(projectId,output.output_id,state.revision,chapter.id,Object.values(edits),undefined,undefined,header.source_sha256)
        : keepScope ? await saveWordChapter(projectId, output.output_id, state.revision, chapter.id,
            Object.values(edits), undefined, undefined, undefined, keepScope)
        : await saveWordChapter(projectId, output.output_id, state.revision, chapter.id, Object.values(edits),
            undefined, ...(sources.length ? [sources] : []));
      if (active.current) {
        if (preparing || purposeKey) discardPending();
        if (session) {session.reset();setEditorReset(value=>value+1);}
        setEdits({}); setMethodCells([]); setPhotos([]); setPhotoPlan(undefined); dirtyCallback.current?.(false); setNotice(isHeader || isSample ? '' : 'Chapter saved.'); onChanged(updated);
        return updated;
      }
    } catch (reason) {
      if (!active.current) return;
      const refreshed = header && refreshHeaderSources && reason instanceof ApiRequestError && reason.status === 409
        ? await refreshHeaderSources().catch(() => false) : false;
      if (active.current) setError(refreshed
        ? 'The header sources changed. Your edits are still here. Review the refreshed values and save again.'
        : reason instanceof Error ? reason.message : 'Unable to save this chapter.');
    }
    finally { release(); if (active.current) setBusy(false); }
  }
  const steps = state.context.steps;
  const selected = new Set(scope.map(stepKey));
  const currentTable = chapter.number === 2 && nextBlock?.kind === 'table' ? nextBlock : null;
  const currentRows = currentTable && (edits[currentTable.id]?.rows ?? currentTable.rows);
  const pendingFields = [...new Set(chapter.blocks.flatMap(block => {
    const edit = edits[block.id];
    let values = block.kind === 'paragraph' ? edit?.paragraphs ?? [edit?.text ?? block.text] : (edit?.rows ?? block.rows).flat();
    if (chapter.number === 1 && block.kind === 'paragraph' && block.editable) {
      // The Purpose editor already marks these fields at the point of editing.
      // Keep the summary for damaged placeholders and content outside that editor.
      const edited = edit?.paragraphs !== undefined || edit?.text !== undefined;
      values = values.map(value=>displayText(edited ? value : readablePurpose(value)).replace(inlinePurposeField,' '));
    }
    return [...values, ...(edit?.table_after?.flat() ?? [])].flatMap(value => chapter.number===1
      ? Array.from(readablePurpose(value).matchAll(/(?:\[\s*Enter\s+|\bEnter\s+(?=[\w -]+\]))([\w -]+)|\{\{|\}\}/gi),m=>
        m[1] ? m[1][0].toUpperCase()+m[1].slice(1).trimEnd() : 'Unfinished field')
      : value.match(/\{\{[^{}]*\}\}|\{\{|\}\}/g) ?? []);
  }))];
  const pattern = { name:text.slice(0,64), conditions:'', chapter:chapter.number || 0, text,
    source_name: output?.file_name || '', source_sha256: output?.artifact?.sha256 || '', source_title:chapter.title,
    rows:currentRows?.map((row,r) => row.map((cell,c) => {
      if (!cell.trim()) return '';
      if (r===0 && /^(test condition|maximum t-rise|calculated current|unit|sample|result|revision|date)$/i.test(cell.trim())) return cell.trim();
      return '{{r' + (r+1) + '_c' + (c+1) + '}}';
    })) ?? null, layout:currentTable?.layout ?? null };
  function renderChapterActions(undoRestoresSaved = false) {
    const canDiscard = dirty && (!undoRestoresSaved || otherChanges);
    const hasActions = header?.pending || choices.some(b => b.editable) || chapter.number === 2 ||
      chapter.sample_photos?.some(item => item.editable);
    if (!hasActions || (wording && !canDiscard && saveRef)) return null;
    return <div className="report-chapter-actions">
        {canDiscard && <button type="button" className="report-editor-link" onClick={() => {
          setEdits({}); setMethodCells([]); setPhotos([]); setPhotoPlan(undefined); setMissingPhotos([]);
          setPrevious(undefined); session?.reset();
          if (isHeader || session) setEditorReset(value=>value+1);
          setError(''); setNotice(isHeader ? 'Header edits discarded.' : 'Chapter edits discarded.');
        }}>Discard edits</button>}
        {!saveRef && <button type="button" className="ui-primary-action" disabled={(!dirty && !header?.pending) || headerBlocked}
          onClick={() => void save()}>{isHeader ? 'Save header' : 'Save chapter'}</button>}
    </div>;
  }
  function renderWordingFooter(undoRestoresSaved:boolean) {
    return <>
      {choices.map(block => {
        const edited = edits[block.id];
        if (block.kind === 'table') return <fieldset key={block.id} disabled={!block.editable}>
          <CellEditor rows={edited?.rows ?? block.rows} flags={block.editable ? block.editable_cells : block.rows.map(row=>row.map(()=>false))}
            onChange={rows=>edit(block.id,{rows})} />
        </fieldset>;
        return edited?.table_after && <div key={block.id}><h4>New summary table</h4>
          <CellEditor rows={edited.table_after} onChange={rows=>edit(block.id,{table_after:rows})} /></div>;
      })}
      {renderChapterActions(undoRestoresSaved)}
    </>;
  }
  return <section className="report-word-chapter" data-chapter-id={chapter.id} aria-label={chapter.title + ' content'}>
    {(storageError || failed) && <p role="alert">This browser cannot retain edits. Save or copy your changes before leaving.</p>}
    {hasLocalFiles && <p>Save before leaving. Local photo files cannot be restored by the browser.</p>}
    {!!missingPhotos.length && <p role="alert">Reselect these local photos and check their captions: {missingPhotos.join(', ')}.{' '}
      <button type="button" onClick={()=>{setMissingPhotos([]);setError('');}}>Continue with the current photo selection</button></p>}
    {pendingFields.length > 0 && <p role="status">Fields to complete · {pendingFields.join(', ')}</p>}
    <ChapterFacts chapter={chapter}/>
    {chapter.plan_changed && <p role="alert">The Matrix changed after this Purpose was written. Review its scope.</p>}
    {earlierCustomerCopy && <p role="status">The existing customer copy uses an earlier internal report. Generate a new customer copy to include the current header.</p>}
    <fieldset disabled={disabled || busy}>
      {isHeader ? <WordHeaderFields key={editorReset} blocks={choices} edits={edits} onEdit={edit} header={header}
        feedback={dateFeedback} textPlan={textPlan} discardUnavailable={discardUnavailable}/> : isSample ?
        <SampleChapterFields notesEditor={<ReportNotes chapter={chapter} drafts={drafts} disabled={disabled} />} projectId={projectId} outputId={output?.output_id ?? ''} chapter={chapter}
          revision={state.revision} compare={compareSamples} compareDisabled={compareDisabled || dirty}
          plan={photoPlan} disabled={disabled || busy}
          changePlan={next => { setPhotoPlan(next===chapter.photo_plan ? undefined : next); setNotice(''); setError(''); }}
          sources={state.sources} edits={edits} edit={edit} photos={photos}
          changePhotos={next => { setPhotos(next); setNotice(''); setError(''); }}
          wording={id => {
            const block = choices.find(item => item.id === id);
            if (block?.kind !== 'paragraph') return null;
            const value = edits[id]?.text ?? block.text;
            return <ChapterPatterns key={id} initiallyOpen projectId={projectId} number={3} disabled={disabled || busy}
              current={{...pattern,text:value,name:value.slice(0,64)}} testItems={steps.map(step => step.test_item)}
              onUse={item => edit(id,{text:item.text,pattern_id:item.id})} />;
          }} /> : <>
      {wording ? <>
        <PurposeSession.Provider value={session}><WordingChapter key={editorReset} chapter={chapter} projectId={projectId} outputId={output?.output_id ?? ''} revision={state.revision}
          edits={edits} disabled={disabled || busy} auto={!!automatic}
          checkBasis={checkBasis} renderFooter={renderWordingFooter}
          onChange={next=>{setEdits(next); setNotice(''); setError('');}}
          legacy={target?.kind === 'paragraph' && target.editable && !draft?.paragraphs && <>
        {chapter.number === 1 && !chapter.wording && !!chapter.purpose_suggestions?.length && <details>
          <summary>Draft from project information</summary>
          <label>Test scope<select value={purposeChoice} onChange={e => setPurposeChoice(e.target.value)}>
            <option value="">Choose scope</option>
            {chapter.purpose_suggestions.map(option => <option key={option.label}>{option.label}</option>)}
          </select></label>
          {purpose && <><blockquote>{purpose.text}</blockquote>
            <button type="button" onClick={() => edit(target.id,{text:purpose.text})}>Use in selected paragraph</button></>}
        </details>}
        {chapter.number === 1 && state.live?.legacy_purpose && state.live.legacy_purpose !== text &&
          <details className="report-legacy-purpose"><summary>Earlier project Purpose available</summary>
            <blockquote>{state.live.legacy_purpose}</blockquote>
            <button type="button" onClick={() => {
              if (!text.trim() || window.confirm('Replace the selected paragraph in the editor? Review it before saving.'))
                edit(target.id,{text:state.live!.legacy_purpose});
            }}>Use earlier wording</button>
          </details>}
        {chapter.number === 1 ? !chapter.wording && <details className="report-purpose-wording"><summary><UiIcon name="library" />Reuse historical wording<UiIcon name="chevron-down" /></summary><PurposeWordingLibrary text={text} templateId={null} disabled={disabled || busy}
          onUse={item => edit(target.id,{text:item.text,pattern_id:item.id})} /></details> :
          <ChapterPatterns key={target.id} projectId={projectId} number={chapter.number || 0} current={pattern} tableOnly={!!chapter.wording}
            testItems={steps.filter(s => !selected.size || selected.has(stepKey(s))).map(s => s.test_item)}
            disabled={disabled || busy} onUse={applyPattern} />}
          </>} /></PurposeSession.Provider>
      </> : <>
      {choices.length > 1 && <label>{state.live?.internal?'Report paragraph or table':'Word paragraph or table'}<select value={targetId} onChange={e => setTargetId(e.target.value)}>
        {choices.map((b,i) => <option key={b.id} value={b.id}>{i+1}. {b.kind === 'paragraph' ? b.text.slice(0,90) || 'Empty paragraph' : 'Table · ' + b.rows.length + ' rows · ' + (b.rows[0] ?? []).slice(0,3).join(' / ')}</option>)}
      </select></label>}
      {choices.length === 0 && <p>No paragraphs or tables found in this chapter.</p>}
      {target && !target.editable && <div>
        {state.live?.internal && <p role="status">Protected content · This object is retained and cannot be edited here.</p>}
        {target.kind === 'paragraph' ? <p>{target.text}</p> :
          <div style={{overflowX:'auto'}}><table><tbody>{target.rows.map((row,i) =>
            <tr key={i}>{row.map((cell,j) => <td key={j}>{cell}</td>)}</tr>)}</tbody></table></div>}
      </div>}
      {target?.kind === 'paragraph' && target.editable && <><label className="report-chapter-paragraph">{singleBlock ? 'Paragraph 1' : 'Paragraph text'}<textarea rows={singleBlock ? 3 : 5} value={text}
        onChange={e => edit(target.id, {text:e.target.value})} /></label>
        {chapter.number != null && <ChapterPatterns key={target.id} projectId={projectId} number={chapter.number} current={pattern}
          testItems={steps.map(s => s.test_item)} disabled={disabled || busy} onUse={applyPattern} />}
        {draft?.table_after && <><h4>New summary table</h4><CellEditor rows={draft.table_after} onChange={rows => edit(target.id,{table_after:rows})} /></>}
      </>}
      {target?.kind === 'table' && target.editable && (chapter.number === 5 && isMethodTable(target)
        ? <MethodTable key={target.id} projectId={projectId} block={target} rows={draft?.rows ?? target.rows} cells={methodCells}
            change={(rows,cells) => { edit(target.id,{rows}); setMethodCells(cells); }} />
        : <CellEditor rows={draft?.rows ?? target.rows} flags={target.editable_cells}
        onChange={rows => edit(target.id,{rows})} />)}
      </>}
      {target && draft && !wording && <details><summary>Original {state.live?.internal?'report':'Word'} content at this location</summary>
        {target.kind === 'paragraph' ? <blockquote>{target.text}</blockquote> :
          <div style={{overflowX:'auto'}}><table><tbody>{target.rows.map((row,i) => <tr key={i}>
            {row.map((value,j) => <td key={j}>{value}</td>)}</tr>)}</tbody></table></div>}
      </details>}
      </>}
      {!wording && renderChapterActions()}
    </fieldset>
    {notice && <p role="status">{notice}</p>}{error && <p ref={errorMessage} role="alert">{error}</p>}
  </section>;
}

export function WordChapterEditor(props: Props) {
  return <ChapterContents key={[props.projectId, props.state.outputs.at(-1)?.output_id, props.state.revision, props.chapter.id].join('/')} {...props} />;
}
