import { useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import type { MatrixEditorSessionDraftSaveRequest as Draft } from "../../api/client";
import { previewSteps, type StepProjection } from "../../api/matrixDefinition";
import { ActionButton, IconButton } from "../../components/common/Actions";
import { UiIcon } from "../../components/common/UiIcon";
import { MatrixAutoGrowTextarea } from "./MatrixAutoGrowTextarea";
import type { GroupColumn } from "./matrixEditorDraftModel";
import type { StepPreviewRow } from "./matrixStepWorkspaceModel";

export type MatrixStepWorkspaceView = {
  groupName: string | null;
  itemSectionNotes: string[];
  rows: StepPreviewRow[];
  sampleNotes: string[];
  sampleValue: string;
  stepNotes: string[];
};

type Field = "description" | "requirement";

type Props = {
  projectId?: string;
  draft: Draft;
  groups: GroupColumn[];
  group: GroupColumn | null;
  onSelect: (id: string) => void;
  onChangeSample: (value: string) => void;
  onChangeStep: (key: string, field: Field, value?: string) => void;
  readOnly: boolean;
  view: MatrixStepWorkspaceView;
};

const destinations = [
  ["test_record", "Test Record"], ["report_4", "Report §4"], ["report_5", "Report §5"],
  ["report_6", "Report §6"], ["workbook", "Workbook"], ["appendix", "Appendix"],
] as const;

function OutputDetails({ row, step }: { row: StepPreviewRow; step?: StepProjection }) {
  if (!step) return <p className="mx-warning">Check group inclusion and step numbers. No matching output.</p>;
  const facts = [step.test_type, step.stage, step.quantity, ...step.directions].filter(Boolean);
  return <div className="mx-details">
    <strong>{facts.join(" · ")}</strong>
    {step.baseline && <p>Baseline · {step.baseline}</p>}
    {step.warnings.map((message, i) => <p className="mx-warning" key={i}>{message}</p>)}
    <dl className="mx-output">
      <div><dt>Original</dt><dd>{row.sourceRequirement || "—"}</dd></div>
      {row.manualDescription && <div><dt>Auto description</dt><dd>{step.default_description || "—"}</dd></div>}
      {row.manualRequirement && <div><dt>Auto limit</dt><dd>{step.default_requirement || "—"}</dd></div>}
      {destinations.map(([key, name]) => <div key={key}><dt>{name}</dt><dd>{step.outputs[key] || "—"}</dd></div>)}
    </dl>
  </div>;
}

function moveField(event: KeyboardEvent<HTMLElement>) {
  if (!event.altKey || !["ArrowUp", "ArrowDown"].includes(event.key) ||
      !(event.target instanceof HTMLTextAreaElement)) return;
  const field = event.target.closest<HTMLElement>("[data-field]")?.dataset.field;
  const fields = Array.from(event.currentTarget.querySelectorAll<HTMLTextAreaElement>("[data-field=" + field + "] textarea"));
  const next = fields[fields.indexOf(event.target) + (event.key === "ArrowDown" ? 1 : -1)];
  if (!next) return;
  event.preventDefault();
  next.focus();
  next.scrollIntoView?.({ block: "nearest" });
}

type Projection = { draft: Draft; steps?: StepProjection[]; error?: string };

export function MatrixStepWorkspace({ onChangeSample, onChangeStep, readOnly, view, groups,
  group, onSelect, draft, projectId }: Props) {
  const pane = useRef<HTMLElement>(null);
  const [open, setOpen] = useState<string>();
  const [result, setResult] = useState<Projection>();
  const controller = useRef<AbortController | null>(null);
  useLayoutEffect(() => {
    if (pane.current) pane.current.scrollTop = 0;
    setOpen(undefined);
  }, [group?.id]);
  useLayoutEffect(() => {
    setOpen(undefined);
    setResult(undefined);
    return () => controller.current?.abort();
  }, [draft, projectId]);

  useLayoutEffect(() => {
    const container = pane.current;
    const step = container?.querySelector(".mx-details")?.parentElement;
    const header = container?.querySelector("header");
    if (!container || !step || !header) return;
    const box = step.getBoundingClientRect();
    const hidden = box.bottom - container.getBoundingClientRect().bottom;
    if (hidden > 0) container.scrollTop += Math.min(hidden, box.top - header.getBoundingClientRect().bottom);
  }, [open, result]);

  async function togglePreview(key: string) {
    if (!projectId) return;
    setOpen(open === key ? undefined : key);
    if (open === key || (result?.draft === draft && !result.error)) return;
    const request = new AbortController();
    controller.current = request;
    setResult({ draft });
    try {
      const { steps } = await previewSteps(projectId, draft, request.signal);
      if (!request.signal.aborted) setResult({ draft, steps });
    } catch (err) {
      if (!request.signal.aborted) setResult({ draft, error: err instanceof Error ? err.message : "Preview failed. Retry." });
    }
  }

  const heading = "Group " + (view.groupName ?? "-") + ": " + view.rows.length + " steps";
  const groupId = group?.draftGroupId ?? group?.id;
  return <aside className="matrix-editor-step-workspace" id="mx-steps" ref={pane}
    aria-label="Group Step Workspace" onKeyDown={moveField}>
    <header className="matrix-editor-step-header">
      <div className="mx-switch">
        <h3 className="matrix-editor-step-header-text">{heading}</h3><UiIcon name="chevron-down" />
        <select aria-label="Switch group" value={group?.id ?? ""} onChange={e => onSelect(e.target.value)}>
          {!groups.some(g => g.id === group?.id) && <option value={group?.id ?? ""} disabled>{view.groupName || "Select"}</option>}
          {groups.map(g => <option value={g.id} key={g.id}>{g.name || "Unnamed"}</option>)}
        </select>
      </div>
      {group && <label className="matrix-editor-samples-inline">Samples
        <input className="matrix-editor-inline-input matrix-editor-samples-inline-input"
          disabled={readOnly} value={view.sampleValue} title={view.sampleValue}
          onChange={e => onChangeSample(e.target.value)} />
      </label>}
    </header>
    {!group || !view.rows.length ? <div className="matrix-editor-step-empty">
      {group ? "No steps in this group." : "Select a group header to preview steps."}
    </div> : view.rows.map((row, index) => {
      const duplicate = view.rows[index - 1]?.stepNo === row.stepNo || view.rows[index + 1]?.stepNo === row.stepNo;
      const stepLabel = duplicate ? row.rawToken + " (" + row.sourceTestItem + ")" : String(row.stepNo);
      const expanded = open === row.key && result?.draft === draft;
      const field = (key: Field, label: string, manual: boolean, value: string) =>
        <div data-field={key}>
          <div className="mx-field-label">{label}
            {manual && <span>Manual</span>}
            {manual && <IconButton icon="undo" variant="quiet" disabled={readOnly}
              title={"Restore automatic " + key}
              label={"Restore step " + stepLabel + " " + key} onClick={() => onChangeStep(row.key, key)} />}
          </div>
          <MatrixAutoGrowTextarea ariaLabel={"Step " + stepLabel + " " + key}
            className="matrix-editor-step-output-textarea" disabled={readOnly}
            value={value} onChange={text => onChangeStep(row.key, key, text)} />
        </div>;
      return <section className="mx-step" key={row.key}>
        <div className="mx-step-title">
          <span>{row.rawToken}</span>
          <strong title="Original Test Item">{row.sourceTestItem || "Untitled item"}</strong>
          {projectId && <ActionButton icon="reports" size="compact" variant="quiet"
            aria-label={"Preview step " + stepLabel + " outputs"} aria-expanded={Boolean(expanded)}
            onClick={() => void togglePreview(row.key)}>Preview</ActionButton>}
        </div>
        <div className="mx-fields" title="Alt + ↑ / ↓ to move between steps">
          {field("description", "Step Description", row.manualDescription, row.descriptionValue)}
          {field("requirement", "Requirement", row.manualRequirement, row.requirementValue)}
        </div>
        {expanded && (result.error ? <p role="alert">{result.error}</p> :
          result.steps ? <OutputDetails row={row} step={result.steps.find(step =>
            step.draft_group_id === groupId && step.draft_row_id === row.draftRowId &&
            step.step_sequence === row.stepNo && (step.step_suffix_note ?? "") === (row.suffixNote ?? ""))} /> :
            <p role="status">Checking output…</p>)}
      </section>;
    })}
    {([["Step Notes", view.stepNotes], ["Item/Section Notes", view.itemSectionNotes],
      ["Sample Notes", view.sampleNotes]] as const).map(([title, notes]) => notes.length > 0 &&
      <section key={title} className="matrix-editor-notes-card">
        <h4>{title}</h4>{notes.map((note, i) => <p key={i}>{note}</p>)}
      </section>)}
  </aside>;
}
