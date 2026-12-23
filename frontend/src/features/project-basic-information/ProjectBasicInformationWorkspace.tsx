import { ActionButton, IconButton } from "../../components/common/Actions";
import { PageBack } from "../../components/layout/PageBack";
import { useLayoutEffect, useRef, type ReactElement } from "react";
import type { ProjectBasicInformationResponse, ProjectBasicInformationTestRequirementRow } from "../../api/client";
import { createPortal } from "react-dom";
import { useTopBarActionsRoot } from "../../components/layout/TopBarActionsContext";
import {
  BASIC_INFORMATION_FIELD_PANELS,
  normalizeBasicInformationDateValue,
  type BasicInformationFieldConfig,
  type BasicInformationFieldGroup,
} from "./basicInformationFieldConfig";
import {
  selectBasicInformationMissingLabels,
  testRequirementRowFromValues,
} from "./basicInformationSelectors";
import { BasicInformationSourceReview, ComparedValues, focusReviewField, reviewFieldId } from "./BasicInformationSourceReview";
import {
  type BackToWorkbenchOptions,
  type ProjectBasicInformationInitialValuesMode,
  useProjectBasicInformationModel,
} from "./useProjectBasicInformationModel";

type ProjectBasicInformationWorkspaceProps = {
  projectId: string;
  reviewField?: string;
  initialValuesMode?: ProjectBasicInformationInitialValuesMode;
  onDraftSaved?: () => void;
  onBackToWorkbench: (options: BackToWorkbenchOptions) => void;
};

export function ProjectBasicInformationWorkspace({
  projectId,
  reviewField,
  initialValuesMode = "authoritative",
  onDraftSaved,
  onBackToWorkbench,
}: ProjectBasicInformationWorkspaceProps): ReactElement {
  const topBarActionsRoot = useTopBarActionsRoot();
  const model = useProjectBasicInformationModel({
    projectId,
    initialValuesMode,
    onDraftSaved,
    onBackToWorkbench,
  });
  const missingLabels = selectCurrentMissingLabels(
    model.values,
    selectBasicInformationMissingLabels(model.response)
  );
  const dateValidation = selectDateValidation(model.values);
  const review = model.response?.project_id === projectId && model.response.status === "needs_review" ? model.response : null;
  const activeReviewField = !model.loading && reviewField && review?.changed_source_fields.includes(reviewField)
    ? reviewField : undefined;
  useLayoutEffect(() => {
    if (activeReviewField) focusReviewField(activeReviewField);
  }, [projectId, activeReviewField]);
  const confirmBlocked =
    model.loading ||
    model.confirming ||
    model.saving ||
    model.lifecycleReadonlyView.readonly ||
    !model.confirmationRequired ||
    missingLabels.length > 0 ||
    dateValidation.messages.length > 0;
  const panelIdentity = model.values.dl_number?.trim() || model.identityLabel;
  const ltrIdentity = (
    <section className="basic-information-ltr-card" aria-label="LTR information">
      <span className="basic-information-panel-identity">{panelIdentity}</span>
    </section>
  );
  const topBarLtrIdentity = (
    <div className="basic-information-commandbar" aria-label="Basic Information actions">
      <span
        className="basic-information-commandbar-identity"
        aria-label="Basic Information LTR"
        title={panelIdentity}
      >
        {panelIdentity}
      </span>
    </div>
  );

  return (
    <section className="basic-information-page" aria-label="Project Basic Information">
      <PageBack to={model.returnTarget} onBack={model.back} disabled={model.confirming}
        pending={model.pending} />
      {topBarActionsRoot ? createPortal(topBarLtrIdentity, topBarActionsRoot) : null}
      {model.loading ? (
        <section className="basic-information-surface" aria-busy="true">
          Loading Basic Information...
        </section>
      ) : (
        <section className="basic-information-surface">
          {model.error ? (
            <div className="basic-information-alert is-danger" role="alert">
              {model.error}
            </div>
          ) : null}
          {model.lifecycleReadonlyView.readonly ? (
            <div className="basic-information-alert" role="status">
              <strong>{model.lifecycleReadonlyView.title}</strong>
              <span>{model.lifecycleReadonlyView.message}</span>
            </div>
          ) : null}
          {review && <BasicInformationSourceReview response={review} />}

          {!topBarActionsRoot ? ltrIdentity : null}

          <section className="basic-information-panel-grid">
            {BASIC_INFORMATION_FIELD_PANELS.map((panel) => (
              <section
                key={panel.title}
                className="basic-information-functional-panel"
                aria-label={panel.title}
              >
                {panel.groups.map((group) => (
                  <BasicInformationFieldGroupView
                    key={group.title}
                    group={group}
                    review={review}
                    values={model.values}
                    missingLabels={missingLabels}
                    missingDateLabels={dateValidation.missingLabels}
                    invalidDateLabels={dateValidation.invalidLabels}
                    readOnly={model.lifecycleReadonlyView.readonly}
                    testTypeInSheetOptions={model.testTypeInSheetOptions}
                    onChange={model.updateValue}
                    testRequirementRows={model.testRequirementRows}
                    onTestRequirementRowsChange={model.updateTestRequirementRows}
                  />
                ))}
                {panel.title === "Laboratory execution" &&
                dateValidation.messages.length > 0 ? (
                  <div
                    className="basic-information-panel-hints"
                    role="status"
                    aria-label="Date validation"
                  >
                    <strong>Date checks</strong>
                    <ul>
                      {dateValidation.messages.map((message) => (
                        <li key={message}>{message}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </section>
            ))}
          </section>
        </section>
      )}

      <footer className="basic-information-completion-dock">
        {model.saving ? <span>Saving draft automatically...</span> : null}
        {!model.loading && !model.saving && !model.confirmationRequired ? (
          <span>No Basic Information changes to confirm.</span>
        ) : null}
        <div className="basic-information-completion-actions">
          <button
            type="button"
            className="basic-information-primary-action"
            disabled={confirmBlocked}
            onClick={() => void model.confirm()}
          >
            {model.confirming ? "Confirming..." : "Confirm"}
          </button>
        </div>
      </footer>
    </section>
  );
}

function BasicInformationFieldGroupView({
  group,
  review,
  values,
  missingLabels,
  missingDateLabels,
  invalidDateLabels,
  readOnly,
  testTypeInSheetOptions,
  onChange,
  testRequirementRows,
  onTestRequirementRowsChange,
}: {
  group: BasicInformationFieldGroup;
  review: ProjectBasicInformationResponse | null;
  values: Record<string, string>;
  missingLabels: string[];
  missingDateLabels: string[];
  invalidDateLabels: string[];
  readOnly: boolean;
  testTypeInSheetOptions: string[];
  onChange: (key: string, value: string) => void;
  testRequirementRows?: ProjectBasicInformationTestRequirementRow[];
  onTestRequirementRowsChange: (rows: ProjectBasicInformationTestRequirementRow[]) => void;
}): ReactElement {
  const missingLabelSet = new Set(missingLabels);
  const missingDateLabelSet = new Set(missingDateLabels);
  const invalidDateLabelSet = new Set(invalidDateLabels);
  const fieldGridClassName = [
    "basic-information-field-grid",
    group.layout === "applicationDetails" ? "is-application-details" : "",
    group.layout === "failedItemWithSheetType" ? "is-failed-item-with-sheet-type" : "",
  ]
    .filter(Boolean)
    .join(" ");

  function renderComparison(field: BasicInformationFieldConfig) {
    return review?.changed_source_fields.includes(field.key) ? (
      <ComparedValues id={reviewFieldId(field.key) + "-values"}
        confirmed={review.latest_confirmed?.values[field.key]}
        source={review.field_suggestions[field.key]?.source_value} />
    ) : undefined;
  }

  function renderField(field: BasicInformationFieldConfig, value = values[field.key] ?? "", change = onChange) {
    return <BasicInformationField
      key={field.key}
      field={field}
      comparison={renderComparison(field)}
      value={value}
      missingRequired={missingLabelSet.has(field.label)}
      missingDate={missingDateLabelSet.has(field.label)}
      invalidDateSequence={invalidDateLabelSet.has(field.label)}
      readOnly={readOnly}
      testTypeInSheetOptions={testTypeInSheetOptions}
      onChange={change}
    />;
  }

  const testsField = group.fields.find(field => field.key === "tests_to_be_performed");
  const specificationsField = group.fields.find(field => field.key === "applicable_specifications");

  return (
    <section className="basic-information-field-group">
      {[
        "Product information",
        "Requester information",
        "Application details",
        "Laboratory ownership",
        "Result and commercial",
      ].includes(group.title) ? null : (
        <h4>{group.title}</h4>
      )}
      <div className={fieldGridClassName}>
        {group.fields.map((field) => {
          if (!testsField || !specificationsField) return renderField(field);
          if (field === specificationsField) return null;
          return field === testsField
            ? <BasicInformationTestRequirements
                key={field.key}
                rows={testRequirementRows?.length ? testRequirementRows : [testRequirementRowFromValues(values)]}
                readOnly={readOnly}
                testsField={testsField}
                specificationsField={specificationsField}
                renderField={renderField}
                renderComparison={renderComparison}
                onChange={onTestRequirementRowsChange}
              />
            : renderField(field);
        })}
      </div>
    </section>
  );
}

function BasicInformationTestRequirements({
  rows, readOnly, testsField, specificationsField, renderField, renderComparison, onChange,
}: {
  rows: ProjectBasicInformationTestRequirementRow[];
  readOnly: boolean;
  testsField: BasicInformationFieldConfig;
  specificationsField: BasicInformationFieldConfig;
  renderField: (field: BasicInformationFieldConfig, value: string, change: (key: string, value: string) => void) => ReactElement;
  renderComparison: (field: BasicInformationFieldConfig) => ReactElement | undefined;
  onChange: (rows: ProjectBasicInformationTestRequirementRow[]) => void;
}): ReactElement {
  const editor = useRef<HTMLDivElement>(null);
  const focusRow = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (focusRow.current === null) return;
    editor.current?.querySelectorAll<HTMLTextAreaElement>("textarea")[focusRow.current * 2]?.focus();
    focusRow.current = null;
  }, [rows.length]);

  function update(index: number, field: keyof ProjectBasicInformationTestRequirementRow, value: string) {
    onChange(rows.map((row, position) => position === index ? {...row, [field]: value} : row));
  }

  const columns = [
    {key: "tests_to_be_performed", field: testsField},
    {key: "applicable_specifications", field: specificationsField},
  ] as const;

  return (
    <div className="basic-information-test-requirements" ref={editor}>
      {rows.length === 1 ? (
        <div className="basic-information-field-grid">
          {columns.map(({key, field}) => renderField(field, rows[0][key], (_, value) => update(0, key, value)))}
        </div>
      ) : (
        <table aria-label="Test requirements" className="basic-information-test-requirements-table">
          <thead><tr>
            {columns.map(({key, field}) => {
              const comparison = renderComparison(field);
              return (
                <th key={key} scope="col" id={comparison ? reviewFieldId(key) : undefined}
                  tabIndex={comparison ? -1 : undefined}>
                  {field.label}{field.required ? " *" : ""}
                  {comparison}
                </th>
              );
            })}
            <th scope="col" aria-label="Remove rows" />
          </tr></thead>
          <tbody>{rows.map((row, index) => (
            <tr key={index}>
              {columns.map(({key, field}) => (
                <td key={key}>
                  <textarea aria-label={`${field.label}, row ${index + 1}`} disabled={readOnly} rows={2}
                    value={row[key]} onChange={event => update(index, key, event.target.value)} />
                </td>
              ))}
              <td>
                <IconButton icon="trash" variant="quiet" label={`Remove test requirement, row ${index + 1}`}
                  disabled={readOnly} onClick={() => {
                    focusRow.current = Math.min(index, rows.length - 2);
                    onChange(rows.filter((_, position) => position !== index));
                  }} />
              </td>
            </tr>
          ))}</tbody>
        </table>
      )}
      <ActionButton icon="plus" variant="quiet" size="compact" disabled={readOnly} onClick={() => {
        focusRow.current = rows.length;
        onChange([...rows, testRequirementRowFromValues({})]);
      }}>Add test requirement</ActionButton>
    </div>
  );
}

function BasicInformationField({
  field,
  comparison,
  value,
  missingRequired,
  missingDate,
  invalidDateSequence,
  readOnly,
  testTypeInSheetOptions,
  onChange,
}: {
  field: BasicInformationFieldConfig;
  comparison?: ReactElement;
  value: string;
  missingRequired: boolean;
  missingDate: boolean;
  invalidDateSequence: boolean;
  readOnly: boolean;
  testTypeInSheetOptions: string[];
  onChange: (key: string, value: string) => void;
}): ReactElement {
  const reviewId = comparison ? reviewFieldId(field.key) : undefined;
  const fieldAnchor = reviewId ? { id: reviewId, tabIndex: -1 } : {};
  const comparisonId = reviewId && reviewId + "-values";
  const label =
    field.required && field.kind !== "select" && field.kind !== "radio"
      ? `${field.label} *`
      : field.label;
  const displayValue = field.kind === "date" ? normalizeBasicInformationDateValue(value) : value;
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const shouldAutoGrowText = field.kind === "textarea" || field.kind === "text";
  const fieldClassName = [
    "basic-information-field",
    shouldAutoGrowText ? "is-textarea" : "",
    field.compact ? "is-compact" : "",
    field.layout === "full" ? "is-full" : "",
    field.layout === "third" ? "is-third" : "",
    field.layout === "quarter" ? "is-quarter" : "",
    field.layout === "narrowQuarter" ? "is-narrow-quarter" : "",
    field.layout === "wideQuarter" ? "is-wide-quarter" : "",
    field.layout === "wideRemainder" ? "is-wide-remainder" : "",
    missingDate ? "is-missing-date" : "",
    missingRequired ? "is-missing-required" : "",
    invalidDateSequence ? "is-invalid-sequence" : "",
    comparison ? "has-source-review" : "",
  ]
    .filter(Boolean)
    .join(" ");

  useLayoutEffect(() => {
    if (!shouldAutoGrowText || !textareaRef.current) {
      return;
    }
    const textarea = textareaRef.current;
    textarea.style.height = "auto";
    if (textarea.scrollHeight > 0) {
      textarea.style.height = `${textarea.scrollHeight}px`;
    }
  }, [shouldAutoGrowText, value]);

  if (shouldAutoGrowText) {
    return (
      <label className={fieldClassName} {...fieldAnchor}>
        <span>{label}</span>
        <textarea
          ref={textareaRef}
          aria-label={field.label}
          aria-describedby={comparisonId}
          disabled={readOnly}
          rows={1}
          placeholder={field.placeholder}
          value={value}
          onChange={(event) => onChange(field.key, event.target.value)}
        />
        {comparison}
      </label>
    );
  }
  if (field.kind === "select") {
    const options = selectFieldOptions(field, testTypeInSheetOptions);
    const shouldPreserveUnknownOption = field.preserveUnknownOption !== false;
    const selectValue = options.includes(value)
      ? value
      : shouldPreserveUnknownOption
        ? value
        : field.defaultValue ?? options[0] ?? "";
    return (
      <label className={fieldClassName} {...fieldAnchor}>
        <span>{label}</span>
        <select
          aria-label={field.label}
          aria-describedby={comparisonId}
          disabled={readOnly}
          value={selectValue}
          onChange={(event) => onChange(field.key, event.target.value)}
        >
          {field.placeholder && !selectValue && <option value="">{field.placeholder}</option>}
          {(
            shouldPreserveUnknownOption && value && !options.includes(value)
              ? [value]
              : []
          ).map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
          {options.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
        {comparison}
      </label>
    );
  }
  if (field.kind === "radio") {
    return (
      <fieldset className={`${fieldClassName} basic-information-radio-field`} {...fieldAnchor}>
        <legend>{label}</legend>
        <div className="basic-information-radio-options">
          {(field.options ?? []).map((option) => (
            <label key={option} className="basic-information-radio-option">
              <input
                type="radio"
                aria-describedby={comparisonId}
                name={field.key}
                value={option}
                checked={value === option}
                disabled={readOnly}
                onChange={(event) => onChange(field.key, event.target.value)}
              />
              <span>{option}</span>
            </label>
          ))}
        </div>
        {comparison}
      </fieldset>
    );
  }
  return (
    <label className={fieldClassName} {...fieldAnchor}>
      <span>{label}</span>
      <input
        aria-label={field.label}
        aria-describedby={comparisonId}
        type={field.kind === "date" ? "date" : "text"}
        value={displayValue}
        disabled={readOnly}
        readOnly={field.kind === "readonly"}
        onChange={(event) => onChange(field.key, event.target.value)}
      />
      {comparison}
    </label>
  );
}

function selectFieldOptions(
  field: BasicInformationFieldConfig,
  testTypeInSheetOptions: string[]
): string[] {
  if (field.optionSource === "testTypeInSheet") {
    return testTypeInSheetOptions;
  }
  return field.options ?? [];
}

function selectCurrentMissingLabels(
  values: Record<string, string>,
  responseMissingLabels: string[]
): string[] {
  const missingLabels = new Set(responseMissingLabels);
  BASIC_INFORMATION_FIELD_PANELS.flatMap((panel) =>
    panel.groups.flatMap((group) => group.fields)
  ).forEach((field) => {
    if (!field.required) {
      return;
    }
    if (!(values[field.key] ?? "").trim()) {
      missingLabels.add(field.label);
    } else {
      missingLabels.delete(field.label);
    }
  });
  return Array.from(missingLabels);
}

type DateValidationResult = {
  missingLabels: string[];
  invalidLabels: string[];
  messages: string[];
};

function selectDateValidation(values: Record<string, string>): DateValidationResult {
  const missingLabels = new Set<string>();
  const invalidLabels = new Set<string>();
  const messages = new Set<string>();
  const dates = {
    dateLabReceivedSamples: {
      label: "Lab Received Samples",
      value: values.date_lab_received_samples,
      date: parseBasicInformationDate(values.date_lab_received_samples),
    },
    requestedCompletionDate: {
      label: "Requested Completion Date",
      value: values.requested_completion_date,
      date: parseBasicInformationDate(values.requested_completion_date),
    },
  };

  Object.values(dates).forEach((dateField) => {
    if (!normalizeBasicInformationDateValue(dateField.value ?? "")) {
      missingLabels.add(dateField.label);
    }
  });

  const markIfAfter = (
    earlierKey: keyof typeof dates,
    laterKey: keyof typeof dates,
    message: string
  ) => {
    const earlier = dates[earlierKey];
    const later = dates[laterKey];
    if (earlier.date && later.date && earlier.date.getTime() > later.date.getTime()) {
      invalidLabels.add(earlier.label);
      invalidLabels.add(later.label);
      messages.add(message);
    }
  };

  markIfAfter(
    "dateLabReceivedSamples",
    "requestedCompletionDate",
    "Lab Received Samples must not be later than Requested Completion Date."
  );

  return {
    missingLabels: Array.from(missingLabels),
    invalidLabels: Array.from(invalidLabels),
    messages: Array.from(messages),
  };
}

function parseBasicInformationDate(value: string | undefined): Date | null {
  const normalizedValue = normalizeBasicInformationDateValue(value ?? "");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(normalizedValue)) {
    return null;
  }
  const [year, month, day] = normalizedValue.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, day));
}
