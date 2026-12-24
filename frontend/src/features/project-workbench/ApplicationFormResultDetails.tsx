import type { ApplicationFormResultDetails } from "../../api/client";

export function ApplicationFormResult({details}: {details: ApplicationFormResultDetails}) {
  const published = details.verification_source === "submitted_material";
  return <div className="application-form-result">
    {(["updated", "unchanged"] as const).map(group => {
      const entries = details[group];
      if (!entries) return null;
      const label = `${entries.length} ${group === "updated" ? "updated" : "already matched"}`;
      return entries.length ? <details key={group}>
        <summary>{label}</summary>
        <ul>{entries.map((entry, index) => <li key={index}>
          {entry.field}{entry.row !== undefined && ` · Row ${entry.row}`}
        </li>)}</ul>
      </details> : <p key={group}>{label}</p>;
    })}
    {details.section2.length > 0 && <details>
      <summary>{published ? "Section 2 · Submitted Material verification" : "Section 2 · Saved Word verification"}</summary>
      <table aria-label="Section 2 field comparison">
        <thead><tr><th scope="col">Field</th><th scope="col">Project confirmed</th><th scope="col">{published ? "Read from submitted file" : "Saved Word"}</th></tr></thead>
        <tbody>{details.section2.map(row => <tr key={row.field}>
          <th scope="row">{row.field}</th><td>{row.confirmed_value ?? "Not confirmed"}</td>
          <td>{row.saved_value === null ? "Could not read" : row.saved_value || "Blank"}</td>
        </tr>)}</tbody>
      </table>
    </details>}
    {details.sample_table === "preserved" && <p>Test Sample Information · Preserved as supplied</p>}
  </div>;
}
