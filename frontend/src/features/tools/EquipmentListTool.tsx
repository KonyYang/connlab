import { catalog, ToolLabel } from "./ToolLabel";
import { useEffect, useRef, useState, type ReactElement } from "react";
import { updateStandaloneEquipmentList, type EquipmentReview } from "../../api/client";
import { EquipmentSourceDialog, type EquipmentSourceSelection } from "./EquipmentSourceDialog";
import { ToolsFeedback } from "./ToolsFeedback";

export function EquipmentListTool(): ReactElement {
  const [report, setReport] = useState<File | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState<string | null>(null);
  const [review, setReview] = useState<EquipmentReview | null>(null);
  const token = useRef(0);
  const running = useRef(false);
  const reportInput = useRef<HTMLInputElement>(null);
  const openButton = useRef<HTMLButtonElement>(null);
  useEffect(() => () => { token.current += 1; }, []);

  function clearFeedback(): void {
    setError(null);
    setName(null);
    setReview(null);
  }

  async function run(source: EquipmentSourceSelection): Promise<void> {
    if (running.current) return;
    clearFeedback();
    if (!report) { setError("Select an Internal Report .docx first."); return; }
    const current = ++token.current;
    running.current = true;
    setBusy(true);
    try {
      const result = await updateStandaloneEquipmentList(report, source);
      if (current !== token.current) return;
      const fileName = result.fileName ?? `${report.name.replace(/\.docx$/i, "")}_EquipmentUpdated.docx`;
      const url = URL.createObjectURL(result.blob);
      const anchor = document.createElement("a");
      try {
        anchor.href = url;
        anchor.download = fileName;
        document.body.append(anchor);
        anchor.click();
      } finally {
        anchor.remove();
        URL.revokeObjectURL(url);
      }
      setName(fileName);
      setReview(result.review);
      setDialogOpen(false);
    } catch (caught) {
      if (current === token.current) setError(caught instanceof Error ? caught.message : "ConnLab could not complete the report copy. In Settings, choose Export diagnostic package and send the ZIP for support.");
    } finally {
      if (current === token.current) { running.current = false; setBusy(false); }
    }
  }

  return <article className="tools-action-group" aria-label="Update Equipment List">
    <input ref={reportInput} type="file" hidden aria-label="Internal Report for Equipment Update" accept=".docx" disabled={busy}
      onChange={(event) => {
        const file = event.target.files?.[0] ?? null;
        event.target.value = "";
        if (running.current || !file) return;
        setReport(file); clearFeedback(); setDialogOpen(true);
      }} />
    <button ref={openButton} className="tool-row" aria-label={catalog.equipment.title} type="button" title="Select an internal report to update its equipment list." disabled={busy || dialogOpen}
      onClick={() => reportInput.current?.click()}>
      <ToolLabel id="equipment" />
    </button>
    {dialogOpen && report && <EquipmentSourceDialog reportName={report.name} busy={busy} error={error}
      returnFocus={openButton} onCancel={() => { if (!running.current) setDialogOpen(false); }} onUpdate={run}
      onSourceChange={() => setError(null)} />}
    {(name || review) && <ToolsFeedback><div className="tools-action-feedback">
      {name && <p className="tools-feedback tools-feedback-success" role="status" aria-label="Downloaded File">{name}</p>}
      {review && <EquipmentReviewFeedback review={review} />}
    </div></ToolsFeedback>}
  </article>;
}

function EquipmentReviewFeedback({ review }: { review: EquipmentReview }): ReactElement | null {
  const categories = [
    ["unmatched", "Equipment IDs not found in the calibration workbook", "Use DG-Q-XXXX or DG-L-XXXX with four digits (e.g., DG-Q-0913). If an ID is correct but missing, add it to the workbook."],
    ["incomplete", "Missing Information", "Complete the equipment information in the calibration workbook."],
    ["expired", "Expired Calibration", "Confirm calibration validity before using the report."],
  ] as const;
  const issues = categories.filter(([key]) => review[key].length || review.omitted[key]);
  if (!issues.length) return null;
  return <div className="tools-equipment-review" role="alert">
    <h4>Equipment List Needs Review</h4>
    {issues.map(([key, label, guidance]) => <p key={key}>
      {label}: {review[key].join(", ")}{review.omitted[key] ? ` (+${review.omitted[key]} more)` : ""}. {guidance}
    </p>)}
  </div>;
}
