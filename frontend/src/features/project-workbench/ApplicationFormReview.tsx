import { useEffect, useRef, useState } from "react";
import {
  reviewProjectApplicationForm, type ApplicationFormComparison,
  type ApplicationFormReview, type ApplicationFormReviewApproval, type ApplicationFormReviewOptions,
} from "../../api/client";
import { LegacyApplicationSourceRecovery } from "./LegacyApplicationSourceRecovery";

type Row = ApplicationFormComparison["rows"][number];

export function ApplicationFormReviewPanel({projectId, disabled, onApprove, onCancel, sanitizeMessage}: {
  projectId: string; disabled: boolean;
  onApprove: (approval: ApplicationFormReviewApproval) => void;
  onCancel: () => void;
  sanitizeMessage: (message: string) => string;
}) {
  const [review, setReview] = useState<ApplicationFormReview>();
  const [options, setOptions] = useState<ApplicationFormReviewOptions>({});
  const [error, setError] = useState<string>();
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<string[]>([]);
  const revision = useRef(0);
  const heading = useRef<HTMLElement>(null);

  async function read(next: ApplicationFormReviewOptions) {
    const request = ++revision.current;
    setOptions(next);
    setLoading(true);
    setError(undefined);
    setReview(undefined);
    try {
      const response = await reviewProjectApplicationForm(projectId, next);
      if (request !== revision.current) return;
      setReview(response);
      setSelected("token" in response ? response.rows.filter(row => row.recommended).map(row => row.key) : []);
    } catch (failure) {
      if (request === revision.current) setError(sanitizeMessage(
        failure instanceof Error ? failure.message : "Could not check the Application Form.",
      ));
    } finally {
      if (request === revision.current) setLoading(false);
    }
  }

  useEffect(() => {
    heading.current?.focus();
    void read({});
    return () => {revision.current++;};
  }, [projectId]);
  useEffect(() => {
    if (review || error) heading.current?.scrollIntoView?.({block: "start"});
  }, [review, error]);

  const proposal = review && "token" in review ? review : undefined;
  const available = proposal?.rows.filter(row => row.selectable).map(row => row.key) ?? [];
  const differences = proposal?.rows.filter(row => row.state !== "same") ?? [];
  const same = proposal?.rows.filter(row => row.state === "same") ?? [];
  const canSubmit = Boolean(proposal && (proposal.can_create || selected.length > 0));
  function update(field: string, checked: boolean) {
    setSelected(previous => checked ? [...previous, field] : previous.filter(key => key !== field));
  }

  return <section ref={heading} tabIndex={-1} className="project-files-replacement" aria-label="Application Form differences">
    <h3>Application Form differences</h3>
    {loading && <p role="status">Reading the current request…</p>}
    {error && <p role="alert">{error}</p>}
    {review && !("token" in review) && <>
      <p role="status">{sanitizeMessage(review.message)}</p>
      {review.candidates?.map(name => <button key={name} className="ui-secondary-action" type="button" disabled={disabled || loading}
        onClick={() => void read({candidate: name})}>{name}</button>)}
      {review.can_rebuild && <button className="ui-secondary-action" type="button" disabled={disabled || loading}
        onClick={() => void read({rebuild: true})}>Review reconstruction</button>}
      {review.can_rebuild && <LegacyApplicationSourceRecovery key={projectId} projectId={projectId} disabled={disabled || loading} />}
    </>}
    {proposal && <>
      <p>{proposal.file_name}</p>
      {proposal.source === "recovery" && <p>The original intake document is available. Recovery cannot restore edits made only to the missing working file.</p>}
      {proposal.source === "template" && <p>Create a request from registered project data. External edits, customer signatures and approvals are not recoverable from the template.</p>}
      {differences.length === 0 && <p>No field changes are needed.</p>}
      {available.length > 1 && <div className="project-files-review-actions">
        <button className="ui-secondary-action" type="button" disabled={disabled} onClick={() => setSelected(available)}>Select all available</button>
        <button className="ui-secondary-action" type="button" disabled={disabled} onClick={() => setSelected([])}>Clear selection</button>
      </div>}
      <ComparisonRows rows={differences} selected={selected} disabled={disabled} onChange={update} />
      {same.length > 0 && <details><summary>{same.length} matching fields</summary>
        <ComparisonRows rows={same} selected={selected} disabled={disabled} onChange={update} />
      </details>}
      {proposal.tables.some(table => table.word.length || table.connlab.length) && <details>
        <summary>Sample and test tables</summary>
        {proposal.tables.filter(table => table.word.length || table.connlab.length).map(table =>
          <section key={table.label}>
            <h4>{table.label}</h4>
            <ComparisonRows rows={Array.from({length: Math.max(table.word.length, table.connlab.length)}, (_, index) => ({
              key: String(index), label: `Row ${index + 1}`, word: table.word[index] ?? null,
              connlab: table.connlab[index] ?? null, state: "unreadable", selectable: false, recommended: false,
            }))} selected={[]} disabled onChange={update} />
          </section>)}
      </details>}
    </>}
    <div className="project-files-review-actions">
      <button className="ui-secondary-action" type="button" onClick={onCancel}>Cancel review</button>
      <button className="ui-primary-action" type="button" disabled={disabled || loading || !canSubmit}
        onClick={() => proposal && onApprove({...options, token: proposal.token, fields: selected, create: proposal.can_create,
          ...(proposal.operation_id ? {review_operation_id: proposal.operation_id} : {}),
        })}>
        {proposal?.can_create ? "Confirm creation" : "Confirm selected changes"}
      </button>
    </div>
  </section>;
}

function ComparisonRows({rows, selected, disabled, onChange}: {
  rows: Row[]; selected: string[]; disabled: boolean; onChange: (key: string, checked: boolean) => void;
}) {
  if (!rows.length) return null;
  return <div className="project-files-comparison">
    <table>
      <thead><tr><th scope="col">Field</th><th scope="col">Current Word</th><th scope="col">ConnLab</th><th scope="col">Update</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.key}>
        <th scope="row">{row.label}</th>
        <td>{row.word ?? (row.state === "unreadable" ? "Not verified" : "—")}</td>
        <td>{row.state === "different" ? <strong>{row.connlab}</strong> : row.connlab ?? "—"}</td>
        <td>{row.selectable ? <input type="checkbox" aria-label={`Update ${row.label}`} checked={selected.includes(row.key)}
          disabled={disabled} onChange={event => onChange(row.key, event.target.checked)} /> :
          row.state === "same" ? "Matches" : row.state === "unreadable" ? "Review in Word" : "Keep Word value"}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}
