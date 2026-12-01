import type { ReactElement } from "react";
import type { ProjectBasicInformationResponse, ProjectBasicInformationSampleRow } from "../../api/client";
import { BASIC_INFORMATION_FIELD_GROUPS } from "./basicInformationFieldConfig";
import { sourceReviewFieldLabel } from "./basicInformationSelectors";

const editableFields = new Set(BASIC_INFORMATION_FIELD_GROUPS.flatMap(group => group.fields.map(field => field.key)));

export function reviewFieldId(key: string): string {
  return `basic-information-review-${key}`;
}

export function focusReviewField(key: string): void {
  const field = document.getElementById(reviewFieldId(key));
  if (!field) return;
  const control = field.querySelector<HTMLElement>("input:checked:not(:disabled)")
    ?? field.querySelector<HTMLElement>("textarea:not(:disabled), select:not(:disabled), input:not(:disabled)");
  (control ?? field).focus({ preventScroll: true });
  field.scrollIntoView?.({ block: control ? "center" : "start" });
}

function displayValue(value?: string | number | null): string {
  return String(value ?? "").trim() || "Not provided";
}

export function ComparedValues({ confirmed, source, id }: {
  confirmed?: string | number | null;
  source?: string | number | null;
  id?: string;
}): ReactElement {
  return <span className="basic-information-review-values" id={id}>
    <span><strong>Confirmed</strong><span>{displayValue(confirmed)}</span></span>
    <span><strong>Current source</strong><span>{displayValue(source)}</span></span>
  </span>;
}

export function BasicInformationSourceReview({ response }: { response: ProjectBasicInformationResponse }): ReactElement {
  const changes = response.changed_source_fields;
  return <>
    {changes.length > 1 && (
      <nav className="basic-information-review-nav" aria-label="Fields to review">
        {changes.map(key => <button type="button" key={key} onClick={() => focusReviewField(key)}>
          {sourceReviewFieldLabel(key)}
        </button>)}
      </nav>
    )}
    {changes.filter(key => !editableFields.has(key)).map(key => (
      <section key={key} id={reviewFieldId(key)} tabIndex={-1}
        className="basic-information-review-other" aria-label={sourceReviewFieldLabel(key)}>
        <h3>{sourceReviewFieldLabel(key)}</h3>
        {key === "sample_information"
          ? <SampleChanges confirmed={response.latest_confirmed?.sample_rows} source={response.current_source_sample_rows} />
          : <ComparedValues confirmed={response.latest_confirmed?.values[key]} source={response.field_suggestions[key]?.source_value} />}
      </section>
    ))}
  </>;
}

const sampleColumns = [
  ["product_name", "Product name"], ["part_number", "Part number"],
  ["lot_or_traceability", "Lot / traceability"], ["material", "Material"],
  ["plating", "Plating"], ["lubricant", "Lubricant"], ["housing_material", "Housing material"],
  ["revision", "Revision"], ["quantity", "Quantity"],
] as const;

function SampleChanges({ confirmed, source }: {
  confirmed?: ProjectBasicInformationSampleRow[];
  source?: ProjectBasicInformationSampleRow[];
}): ReactElement {
  if (!confirmed || !source) return <p>Sample details are unavailable for comparison.</p>;
  const previous = new Map(confirmed.map(row => [row.row_index, row]));
  const current = new Map(source.map(row => [row.row_index, row]));
  const differences: ReactElement[] = [];
  for (const index of Array.from(new Set([...previous.keys(), ...current.keys()])).sort((a, b) => a - b)) {
    const before = previous.get(index);
    const after = current.get(index);
    if (!before || !after) {
      differences.push(<p key={`row-${index}`}>Sample {index + 1} {before ? "removed" : "added"}</p>);
    }
    for (const [key, label] of sampleColumns) {
      if ((before?.[key] ?? "") === (after?.[key] ?? "")) continue;
      differences.push(<div key={`${index}-${key}`}>
        <strong>Sample {index + 1} · {label}</strong>
        <ComparedValues confirmed={before?.[key]} source={after?.[key]} />
      </div>);
    }
  }
  return differences.length
    ? <>{differences}</>
    : <p>The source record changed. The displayed sample details match.</p>;
}
