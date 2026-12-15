import { memo, useLayoutEffect, useRef, type MouseEvent, type RefObject } from "react";
import { MatrixAutoGrowTextarea } from "./MatrixAutoGrowTextarea";
import type { EditableMatrixRow, GroupColumn } from "./matrixEditorDraftModel";

const textFields = [
  ["item", "test item"],
  ["section", "section"],
  ["method", "method"],
  ["condition", "condition"],
  ["requirement", "requirement"],
  ["dayExpression", "day"],
] as const;

type GridActions = {
  selectRow: (rowId: string) => void;
  selectGroup: (groupId: string) => void;
  openRowContextMenu: (event: MouseEvent, rowIndex: number) => void;
  updateTextField: (rowIndex: number, field: typeof textFields[number][0], value: string) => void;
  updateGroupField: (rowIndex: number, groupId: string, value: string) => void;
};

type IndexedRow = { row: EditableMatrixRow; rowIndex: number };

type MatrixGridRowsProps = {
  rows: IndexedRow[];
  groups: GroupColumn[];
  selectedRowId: string | null;
  readOnly: boolean;
  dayErrors: Record<string, string>;
  stepErrors: ReadonlyMap<string, string>;
  actions: GridActions;
};

export function MatrixGridRows({
  rows, groups, selectedRowId, readOnly, dayErrors, stepErrors, actions,
}: MatrixGridRowsProps) {
  // Events must use the latest save and lifecycle guards even when a row skips rendering.
  const handlers = useRef(actions);
  useLayoutEffect(() => { handlers.current = actions; }, [actions]);

  return rows.map(({ row, rowIndex }) => {
    const hasErrors = stepErrors.size > 0 && groups.some((group) => stepErrors.has(`${group.id}-${rowIndex}`));
    return (
      <GridRow
        key={row.id}
        row={row}
        rowIndex={rowIndex}
        groups={groups}
        selected={selectedRowId === row.id}
        readOnly={readOnly}
        dayError={dayErrors[row.id]}
        stepErrors={hasErrors ? stepErrors : undefined}
        handlers={handlers}
      />
    );
  });
}

type GridRowProps = IndexedRow & {
  groups: GroupColumn[];
  selected: boolean;
  readOnly: boolean;
  dayError?: string;
  stepErrors?: ReadonlyMap<string, string>;
  handlers: RefObject<GridActions>;
};

const GridRow = memo(function GridRow({
  row, rowIndex, groups, selected, readOnly, dayError, stepErrors, handlers,
}: GridRowProps) {
  const rowHasNoGroupSteps = groups.every((group) => (row.groups[group.id] ?? "").trim() === "");
  const rowNeedsStepWarning = !row.isSampleRow && rowHasNoGroupSteps;
  return (
    <tr
      className={`${selected ? "matrix-editor-row-selected" : ""}${row.isSampleRow ? " matrix-editor-row-sample" : ""}`.trim() || undefined}
    >
      <td className="matrix-editor-row-selector-cell">
        <button
          type="button"
          className={`matrix-editor-row-selector-button${rowNeedsStepWarning ? " is-step-missing" : ""}${row.isSampleRow ? " is-sample-row" : ""}`}
          aria-label={row.isSampleRow ? `Select sample/instruction row ${rowIndex + 1}` : `Select row ${rowIndex + 1}`}
          title={rowHasNoGroupSteps ? "Missing step number" : undefined}
          onClick={() => handlers.current.selectRow(row.id)}
          onContextMenu={(event) => handlers.current.openRowContextMenu(event, rowIndex)}
        >
          {row.isSampleRow ? "Info" : rowIndex + 1}
        </button>
      </td>
      {textFields.map(([field, label]) => {
        const isDay = field === "dayExpression";
        const missing = !isDay && field !== "section" && !row.isSampleRow && !row[field].trim();
        return (
          <td key={field}>
            <MatrixAutoGrowTextarea
              ariaLabel={`Row ${rowIndex + 1} ${label}`}
              id={isDay ? `day-${row.id}` : undefined}
              className={missing ? "is-empty-required" : isDay && dayError ? "is-invalid" : undefined}
              errorMessage={isDay ? dayError : undefined}
              disabled={readOnly}
              value={row[field]}
              onChange={(value) => handlers.current.updateTextField(rowIndex, field, value)}
            />
          </td>
        );
      })}
      {groups.map((group) => {
        const message = stepErrors?.get(`${group.id}-${rowIndex}`);
        return (
          <td key={group.id}>
            <MatrixAutoGrowTextarea
              ariaLabel={`Row ${rowIndex + 1} ${group.name || "Group"}`}
              id={`step-${group.id}-${row.id}`}
              className={`matrix-editor-inline-input${message !== undefined ? " is-invalid" : ""}`}
              disabled={readOnly}
              errorMessage={message}
              value={row.groups[group.id] ?? ""}
              onFocus={() => handlers.current.selectGroup(group.id)}
              onChange={(value) => handlers.current.updateGroupField(rowIndex, group.id, value)}
            />
          </td>
        );
      })}
    </tr>
  );
});
