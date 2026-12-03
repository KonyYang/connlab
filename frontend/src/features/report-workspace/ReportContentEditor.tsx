import { useCallback, useEffect, useState, type ReactNode } from "react";
import type { ReportAuthoringState } from "../../api/reportAuthoring";
import { runtimeLocalStorage } from "../../runtimeEnvironment";
import { ReportAuthoringPanel } from "./ReportAuthoringPanel";
import { ReportBatchPreparation } from "./ReportBatchPreparation";
import { ReportDocumentReview } from "./ReportDocumentReview";
import { ReportToolsPackageImport } from "./ReportToolsPackageImport";
import { ReportEvidenceResults } from "./ReportEvidenceResults";
import { ReportResultsImport } from "./ReportResultsImport";
import { ReportFactUpdates } from "./ReportFactUpdates";
import { ReportResultUpdate } from "./ReportResultUpdate";
import { ReportPhotoSlots } from "./ReportPhotoSlots";
import { ReportCustomerCopy } from "./ReportCustomerCopy";
import { CustomerReportDownload } from "./CustomerReportDownload";
import { getReportChapters, type ReportChapter } from "../../api/reportChapters";
import { WordChapterEditor } from "./WordChapterEditor";
import { ReportGroupSteps } from "./ReportGroupSteps";
import { ElectricalWorkbookImport } from "./ElectricalWorkbookImport";
import { StepForceImport } from "./StepForceImport";
import type { StepLink } from "./StepReportEvidence";
import "./reportContentEditor.css";

const sections = {
  llcr: "LLCR results", equipment: "Equipment list", photos: "Photos", results: "Test results",
  facts: "Project information", sources: "Sources and decisions", batch: "Batch updates", review: "Document review",
};
type Section = keyof typeof sections;
const dailySections: Section[] = ["llcr", "equipment", "photos", "results", "facts"];
const moreTools: Section[] = ["sources", "batch", "review"];
const chapterForTool: Partial<Record<Section, number>> = {llcr:6, results:6, equipment:7, photos:3, facts:4};
function isSection(value: string | null): value is Section {
  return value !== null && Object.prototype.hasOwnProperty.call(sections, value);
}

type Props = {
  projectId: string; state: ReportAuthoringState; disabled: boolean; llcr: ReactNode; equipment: ReactNode;
  onChanged: (state: ReportAuthoringState) => void; beginOperation: () => (() => void) | null;
  fileActions: ReactNode; openForProjectSave: boolean; step?: StepLink | null;
  onDirtyChange: (dirty: boolean) => void;
  officialCustomerToCheck?: string | null;
};

export function ReportContentEditor({ projectId, state, disabled, beginOperation, onChanged, llcr, equipment, fileActions, openForProjectSave, step, onDirtyChange, officialCustomerToCheck }: Props) {
  const output = state.outputs[state.outputs.length - 1];
  const originalName = state.sources.find(source => source.source_id === output.base_source_id)?.file_name;
  const storageKey = `report-section:${projectId}:${output.base_source_id}`;
  const [selection, setSelection] = useState<string>(() => {
    try { return runtimeLocalStorage.getItem(storageKey) || ""; } catch { return ""; }
  });
  const [attempt, setAttempt] = useState(0);
  const [outline, setOutline] = useState<{ output: string; chapters: ReportChapter[]; error?: string }>();
  useEffect(() => {
    let active = true;
    getReportChapters(projectId, output.output_id, state.revision).then(
      result => { if (active) setOutline({ output: output.output_id, chapters: result.chapters }); },
      error => { if (active) setOutline({ output: output.output_id, chapters: [], error: error instanceof Error ? error.message : "Unable to read the Word outline." }); }
    );
    return () => { active = false; };
  }, [projectId, output.output_id, state.revision, attempt]);
  const chapters = outline?.output === output.output_id ? outline.chapters : [];
  const firstBodyChapter = chapters.find(item => item.number !== 0);
  const linkKey = step ? JSON.stringify([step.matrix, step.group, step.row, step.token]) : "";
  const [handledLink, setHandledLink] = useState("");
  const fromStep = linkKey && linkKey !== handledLink;
  const chapter = (fromStep && chapters.find(item => item.number === 6))
    || chapters.find(item => item.id === selection)
    || (isSection(selection) && chapters.find(item => item.number === chapterForTool[selection]))
    || (!isSection(selection) && firstBodyChapter) || undefined;
  const section: Section = isSection(selection) ? selection : "llcr";
  const activeId = chapter?.id ?? section;
  const interruptedSave = !!state.delivery && state.delivery.status !== 'completed';
  const [customer, setCustomer] = useState(interruptedSave || openForProjectSave);
  const [dirty, setDirty] = useState(false);
  const [savedHeaderOutput, setSavedHeaderOutput] = useState<string>();
  const updateDirty = useCallback((value: boolean) => {
    setDirty(value);
    if (value) setSavedHeaderOutput(undefined);
    onDirtyChange(value);
  }, [onDirtyChange]);
  function choose(value: string) {
    if (dirty) return;
    setSavedHeaderOutput(undefined);
    setHandledLink(linkKey);
    setSelection(value);
    try { runtimeLocalStorage.setItem(storageKey, value); } catch { /* Storage is optional. */ }
  }
  const props = { projectId, state, disabled, beginOperation, onChanged };
  const toolProps = { ...props, disabled: disabled || dirty };
  function sectionButton(id: string, label: string) {
    return <button key={id} type="button" disabled={disabled || dirty}
      aria-current={activeId === id ? "true" : undefined} onClick={() => choose(id)}>{label}</button>;
  }
  function content(section: Section) {
    switch (section) {
      case "llcr": return llcr;
      case "equipment": {
        const evidence = output.evidence;
        const stats = evidence?.statistics;
        const source = evidence?.selection_sha256 ? "Project EquipmentID.docx"
          : state.sources.find(item => item.source_id === evidence?.equipment_source_id)?.file_name
            || (evidence?.references_text ? "Entered equipment IDs" : undefined);
        return <><h3>Equipment list</h3>{stats && <div>
          {source && <p>Source: {source}</p>}
          <p>Equipment rows filled: {stats.filled}</p>
          {stats.unmatched.length > 0 && <p>Missing from the calibration workbook: {stats.unmatched.join(", ")}</p>}
          {stats.incomplete.length > 0 && <p>Incomplete equipment details: {stats.incomplete.join(", ")}</p>}
          {stats.expired.length > 0 && <p>Calibration expired: {stats.expired.join(", ")}</p>}
        </div>}{equipment}</>;
      }
      case "photos": return <ReportPhotoSlots {...props} onChooseSources={() => choose("sources")} />;
      case "facts": return <ReportFactUpdates {...props} />;
      case "sources": return <ReportAuthoringPanel projectId={projectId} sharedState={state} disabled={disabled} onOperationStart={beginOperation} onChanged={onChanged} />;
      case "batch": return <ReportBatchPreparation {...props} />;
      case "review": return <ReportDocumentReview {...props} />;
      case "results": return <>
        <ReportEvidenceResults {...props} />
        <details><summary>Import measurements</summary><ReportResultsImport {...props} /></details>
        <details><summary>Import Tools result package</summary><ReportToolsPackageImport {...props} /></details>
        <ReportResultUpdate {...props} />
      </>;
    }
  }
  function chapterContent(item: ReportChapter) {
    const editor = <WordChapterEditor key={item.id} {...props} chapter={item} onDirtyChange={updateDirty}
      onChanged={updated => {
        if (item.number === 0) setSavedHeaderOutput(updated.outputs.at(-1)?.output_id);
        onChanged(updated);
      }} />;
    const tools: Partial<Record<number, Section[]>> = { 3: ["photos", "facts"], 4: ["facts"], 5: ["facts"], 7: ["equipment"] };
    return <>
      {item.number === 6 && <>
        <ReportGroupSteps {...toolProps} step={step} />
        <details className="report-measurements"><summary>Mating and unmating force workbook</summary><StepForceImport {...toolProps} /></details>
        <div className="report-measurements"><ElectricalWorkbookImport {...toolProps} /></div>
        <details open={selection === "llcr" || undefined}><summary>LLCR dataset and readings</summary><fieldset className="report-context-actions" disabled={dirty}>{content("llcr")}</fieldset></details>
        <details open={selection === "results" || undefined}><summary>Other test results and evidence</summary><fieldset className="report-context-actions" disabled={dirty}>{content("results")}</fieldset></details>
      </>}
      {item.number === 6 ? <details><summary>Word chapter text</summary>{editor}</details> : editor}
      {item.number === 0 && savedHeaderOutput === output.output_id && <p role="status">Header saved.</p>}
      {item.number === 0 && officialCustomerToCheck && <p role="status">
        This working copy has saved header edits. Check the header in {officialCustomerToCheck} before delivery.
      </p>}
      {tools[item.number ?? 0]?.map(id => <details key={id} open={selection === id || undefined}><summary>{sections[id]}</summary><fieldset className="report-context-actions" disabled={dirty}>{content(id)}</fieldset></details>)}
    </>;
  }
  const options = chapters.map(item => ({id: item.id, label: item.title}));
  if (!firstBodyChapter) options.push(...dailySections.map(id => ({id, label: sections[id]})));
  return <section className="report-editor" aria-label="Selected report working copy">
    <header className="report-editor-file"><div className="report-editor-filename"><small>Internal Word working copy</small><strong>{output.file_name}</strong>{originalName && <small>Source: {originalName}</small>}</div>
      <div className="report-editor-file-actions">
        <button type="button" className="ui-secondary-action" disabled={disabled || dirty} onClick={() => setCustomer(true)}>Review and save to project…</button>
        <CustomerReportDownload key={output.output_id} disabled={disabled || dirty || interruptedSave || !output.artifact} begin={beginOperation} changed={onChanged}
        source={output.artifact ? {kind:'working',project:projectId,name:output.file_name, identity:{expected_revision:state.revision,
          output_id:output.output_id,output_sha256:output.artifact.sha256,temperature_result_ids:(state.results || []).filter(r =>
            r.kind === 'temperature' && r.result_id && state.applied_result_ids?.includes(r.result_id)).map(r => r.result_id!)}} : undefined}
        extraActions={pick => <details className="report-file-options"
          onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.open = false; }}
          onKeyDown={e => { if (e.key === 'Escape') { e.currentTarget.open = false; e.currentTarget.querySelector('summary')?.focus(); } }}>
          <summary aria-label="Report file actions" title="Report file actions">•••</summary>
          <div onClick={e => { if ((e.target as HTMLElement).closest('button')) e.currentTarget.closest('details')?.removeAttribute('open'); }}>
            {fileActions}
            <button type="button" disabled={disabled || dirty} className="report-editor-link" onClick={pick}>Use another finished Word for a customer report…</button>
          </div></details>}/>
      </div></header>
    {output.issues.length > 0 && <details className="report-editor-notes"><summary>Review notes ({output.issues.length})</summary>
      <ul>{output.issues.map((issue, i) => <li key={i}>{issue}</li>)}</ul></details>}
    {customer ? <div className="report-editor-detail"><button type="button" className="report-editor-link" disabled={disabled} onClick={() => setCustomer(false)}>Back to report content</button>
      <ReportCustomerCopy {...props} onOpenSection={value => { choose(value); setCustomer(false); }} /></div>
      : outline?.output !== output.output_id ? <p className="report-editor-detail" role="status">Reading Word chapters…</p>
      : <div className="report-editor-columns">
        <nav className="report-editor-list" aria-label="Report sections">
          <strong>{chapters.length ? "Word chapters" : "Report content"}</strong>
          {options.map(item => sectionButton(item.id, item.label))}
          <details open={moreTools.includes(section) && !chapter || undefined}>
            <summary>More tools</summary>{moreTools.map(id => sectionButton(id, sections[id]))}
          </details>
        </nav>
        <label className="report-editor-picker">Report section<select aria-label="Report section" value={activeId} disabled={disabled || dirty} onChange={e => choose(e.target.value)}>
          <optgroup label="Report content">{options.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}</optgroup>
          <optgroup label="More tools">{moreTools.map(id => <option key={id} value={id}>{sections[id]}</option>)}</optgroup>
        </select></label>
        <section className="report-editor-detail" aria-label={chapter?.title ?? sections[section]}>
          {outline?.output === output.output_id && outline.error && <p role="status">Word outline unavailable. <button type="button" disabled={disabled} onClick={() => setAttempt(value => value + 1)}>Retry Word outline</button></p>}
          {!outline.error && !firstBodyChapter && !chapter && <p>No chapter headings were identified in this Word. Its report tools are available below.</p>}
          {chapter ? chapterContent(chapter) : <>
            {fromStep && <ReportGroupSteps {...toolProps} step={step} />}
            {section === "results" && <><StepForceImport {...props}/><ElectricalWorkbookImport {...props}/></>}
            {content(section)}
          </>}
        </section>
      </div>}
  </section>;
}
