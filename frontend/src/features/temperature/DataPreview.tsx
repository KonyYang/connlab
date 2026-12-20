import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { CSSProperties, MouseEvent, ReactNode } from 'react';
import type { ChannelLayout, DataIssue, DataSelection, WorkbookTable } from '../../api/temperature';
import { UiIcon } from '../../components/common/UiIcon';
import { ColumnActions, type ColumnMenuAnchor } from './ColumnActions';
import { RowActions, type RowMenuAnchor } from './RowActions';
import { incompleteSampleGroups } from './sourceColumns';
import { formatSourceReading, sourcePresentation } from './sourcePresentation';
import { scanLabel } from './sourceScan';
import { useDataGridEditing } from './useDataGridEditing';
import { SOURCE_ROW_HEIGHT, useSourceRowWindow } from './useSourceRowWindow';
import { useTemperatureWorkspace } from './temperatureWorkspace';

const SELECTOR_WIDTH = 32;
type ContextMenu = ({ kind: 'column' } & ColumnMenuAnchor) | ({ kind: 'row' } & RowMenuAnchor);

export function DataPreview({ table, selection, layout, issues, disabled, onChange, headingAction, dataParameters, workspaceKey }: {
  table: WorkbookTable; selection: DataSelection; layout?: ChannelLayout | null; issues: DataIssue[];
  disabled: boolean; onChange: (patch: Partial<DataSelection>) => void;
  headingAction?: ReactNode;
  dataParameters?: ReactNode;
  workspaceKey?: string;
}) {
  const grid = useDataGridEditing(table, selection, layout, onChange, workspaceKey);
  const workspace = useTemperatureWorkspace();
  const restored = workspace?.initial?.preview?.key === workspaceKey ? workspace?.initial?.preview : undefined;
  const [menu, setMenu] = useState<ContextMenu | null>(null);
  const [activeRow, setActiveRow] = useState<number | null>(restored?.activeRow ?? null);
  const editor = useRef<HTMLElement>(null);
  const menuRoot = useRef<HTMLDivElement>(null);
  const columnHeaders = useRef(new Map<number, HTMLTableCellElement>());
  const rowSelectors = useRef(new Map<number, HTMLInputElement>());
  const closeMenu = useCallback(() => setMenu(null), []);
  useEffect(() => {
    const outside = (event: PointerEvent) => {
      const target = event.target;
      if (!(target instanceof Node) || editor.current?.contains(target) || menuRoot.current?.contains(target)) return;
      setActiveRow(null);
      grid.clearColumnSelection();
    };
    // The portalled menu belongs to the editor even though it lives under document.body.
    document.addEventListener('pointerdown', outside, true);
    return () => document.removeEventListener('pointerdown', outside, true);
  }, [grid.clearColumnSelection]);
  const columns = useMemo(() => sourcePresentation(table, selection, layout),
    [table, selection.header_row, selection.start_row, selection.end_row, selection.ambient_column,
      selection.current_column, selection.temperature_columns, selection.channel_names, layout]);
  const columnsById = useMemo(() => new Map(columns.map(column => [column.id, column])), [columns]);
  const columnWidth = (column: number) => columnsById.get(column)!.width;
  const incomplete = incompleteSampleGroups(selection, layout);
  const count = Math.max(1, selection.thermocouples_per_sample || 1);
  const total = Math.max(0, selection.end_row - selection.start_row + 1);
  const rowWindow = useSourceRowWindow(selection.start_row, total, restored?.scrollTop, restored?.scrollLeft);
  function savePreview() {
    if (workspaceKey) workspace?.update({ preview: { key: workspaceKey, activeRow,
      scrollTop: rowWindow.viewport.current?.scrollTop ?? 0, scrollLeft: rowWindow.viewport.current?.scrollLeft ?? 0 } });
  }
  useLayoutEffect(savePreview, [activeRow, workspaceKey, workspace?.update]);
  const { rows } = rowWindow;
  const selectedRows = useMemo(() => new Set(grid.selectedRows), [grid.selectedRows]);
  const excludedRows = useMemo(() => new Set(selection.excluded_rows), [selection.excluded_rows]);
  const flaggedRows = useMemo(() => new Set(issues.map(issue => issue.source_row)), [issues]);
  const selectAll = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (selectAll.current) selectAll.current.indeterminate = selectedRows.size > 0 && selectedRows.size < total;
  }, [selectedRows, total]);
  const selectedCount = grid.selectedRows.length + grid.selectedColumns.length;
  const activeIndex = (column: number) => selection.temperature_columns.indexOf(column);
  const groupLabel = (column: number) => !incomplete && activeIndex(column) >= 0 ? `Sample ${Math.floor(activeIndex(column) / count) + 1}` : '';
  const groupClass = (column: number) => {
    if (!groupLabel(column)) return '';
    const index = activeIndex(column);
    return `temperature-sample-${Math.floor(index / count) % 2 ? 'alternate' : 'primary'}${index % count === 0 ? ' temperature-sample-start' : ''}`;
  };
  const role = (column: number) => {
    if (column <= 2) return '';
    if (grid.protectedColumn(column)) return '';
    if (grid.excludedColumns.includes(column)) return 'Excluded';
    if (activeIndex(column) >= 0) return incomplete ? 'Pending Grouping' : '';
    return '';
  };
  const temperatureRole = (column: number) => {
    if (column === selection.ambient_column) return 'ambient';
    if (!grid.protectedColumn(column) && !grid.excludedColumns.includes(column)
      && columnsById.get(column)?.kind === 'temperature' && activeIndex(column) < 0) return 'unused';
    return '';
  };
  const columnDescription = (column: number) => temperatureRole(column) === 'ambient' ? 'Ambient Temperature (Protected)'
    : temperatureRole(column) === 'unused' ? 'Unused Temperature' : role(column) || groupLabel(column);
  const headerClass = (column: number) => [column === 1 ? 'temperature-index-scan' : column === 2 ? 'temperature-index-time' : '',
    temperatureRole(column) === 'ambient' ? 'is-ambient-column' : temperatureRole(column) === 'unused' ? 'is-unused-temperature-column' : '',
    grid.selectedColumns.includes(column) ? 'is-selected-column' : '',
    grid.excludedColumns.includes(column) && !grid.protectedColumn(column) ? 'is-excluded-column' : ''].filter(Boolean).join(' ');
  function openMenu(column: number, trigger: HTMLElement, point?: { left: number; top: number }) {
    if (disabled || !grid.movable(column)) return;
    if (!grid.selectedColumns.includes(column) || grid.selectedColumns.some(selected => !grid.movable(selected))) grid.selectColumns([column]);
    const bounds = trigger.getBoundingClientRect();
    setMenu({ kind: 'column', column, trigger, left: Math.max(8, Math.min(point?.left ?? bounds.left, window.innerWidth - 276)),
      top: Math.max(8, Math.min(point?.top ?? bounds.bottom + 6, window.innerHeight - 300)) });
  }
  function openRowMenu(row: number, point?: { left: number; top: number }) {
    const trigger = rowSelectors.current.get(row);
    if (disabled || !trigger) return;
    grid.selectContextRow(row);
    setActiveRow(row);
    const bounds = trigger.getBoundingClientRect();
    setMenu({ kind: 'row', row, trigger,
      left: Math.max(8, Math.min(point?.left ?? bounds.left, window.innerWidth - 276)),
      top: Math.max(8, Math.min(point?.top ?? bounds.bottom + 6, window.innerHeight - 72)) });
  }
  function openContextMenu(column: number, event: MouseEvent<HTMLElement>) {
    const header = columnHeaders.current.get(column);
    if (!header || disabled || !grid.movable(column)) return;
    event.preventDefault();
    openMenu(column, header, { left: event.clientX, top: event.clientY });
  }
  function runAction(action: () => void) { action(); menu?.trigger.focus(); closeMenu(); }
  return <section ref={editor} className="temperature-data-editor" aria-label="Data Preview">
    <div className="temperature-preview-heading">
      <h3>Data Preview</h3>
      {headingAction}
    </div>
    <div className="temperature-data-toolbar">
      <div className="temperature-data-actions">{selectedCount > 0 && <span>{selectedCount} Selected</span>}
        <button type="button" disabled={disabled || !grid.canRestore} onClick={grid.restore}><UiIcon name="refresh" />Restore</button>
        <button type="button" disabled={disabled || !grid.canUndo} onClick={grid.undo}><UiIcon name="undo" />Undo</button>
        <span>{total - selection.excluded_rows.length} Included / {selection.excluded_rows.length} Excluded Rows</span></div>
      {dataParameters}
    </div>
    {incomplete && <p className="temperature-warning" role="alert">{selection.sample_count != null
      ? `Incomplete sample group. Adjust Samples or restore/move channels so all ${selection.sample_count} samples have the same number of thermocouples.`
      : `Incomplete sample group. Restore columns or move a spare into position; each sample needs ${count} thermocouples.`}</p>}
    <div ref={rowWindow.viewport} className="temperature-table-scroll" role="region" aria-label="Scanner Data Preview" tabIndex={0}
      onScroll={event => { closeMenu(); rowWindow.setScrollTop(event.currentTarget.scrollTop); savePreview(); }}>
      <table className="temperature-source-table" aria-rowcount={total + 1}
        style={{ width: SELECTOR_WIDTH + grid.order.reduce((width, column) => width + columnWidth(column), 0),
          '--temperature-selector-width': `${SELECTOR_WIDTH}px`, '--temperature-scan-width': `${columnWidth(1)}px`,
          '--temperature-row-height': `${SOURCE_ROW_HEIGHT}px` } as CSSProperties}>
        <colgroup><col style={{ width: SELECTOR_WIDTH }} />
          {grid.order.map(column => <col key={column} style={{ width: columnWidth(column) }} />)}</colgroup>
        <thead ref={rowWindow.header}>
        <tr><th className="temperature-row-selector"><input ref={selectAll} type="checkbox" aria-label="Select All Rows" disabled={disabled || !total}
          checked={Boolean(total) && selectedRows.size === total}
          onChange={event => { closeMenu(); grid.selectRows(event.target.checked ? Array.from({ length: total }, (_, index) => selection.start_row + index) : []); }} /></th>
          {grid.order.map(column => <th key={column} className={[headerClass(column), groupClass(column)].filter(Boolean).join(' ')}
            ref={element => { if (element) columnHeaders.current.set(column, element); else columnHeaders.current.delete(column); }}
            tabIndex={!grid.protectedColumn(column) && !disabled ? 0 : undefined}
            aria-label={`Source Column ${column}: ${columnsById.get(column)!.label}`}
            aria-selected={!grid.protectedColumn(column) ? grid.selectedColumns.includes(column) : undefined}
            aria-description={columnDescription(column) || undefined}
            title={columnDescription(column) || undefined}
            aria-haspopup={grid.movable(column) ? 'dialog' : undefined}
            aria-expanded={grid.movable(column) ? menu?.kind === 'column' && menu.column === column : undefined}
            onClick={event => { if (!disabled && !grid.protectedColumn(column)) {
              closeMenu(); event.currentTarget.focus(); grid.selectColumn(column, event);
            } }}
            onContextMenu={event => openContextMenu(column, event)}
            onKeyDown={event => {
              if (event.key === 'ContextMenu' || (event.key === 'F10' && event.shiftKey)) {
                event.preventDefault(); openMenu(column, event.currentTarget);
              } else if (!disabled && !grid.protectedColumn(column) && (event.key === ' ' || event.key === 'Enter')) {
                event.preventDefault(); closeMenu(); grid.selectColumn(column, event);
              }
            }}>
            <span className="temperature-source-title" title={columnsById.get(column)!.original}>
              {columnsById.get(column)!.kind === 'temperature' && column > 2 ? <>
                {columnsById.get(column)!.channel && <span>{columnsById.get(column)!.heading[0]}</span>}
                <input type="text" className="temperature-measurement-name" maxLength={200} disabled={disabled}
                  aria-label={`Measurement Name, ${columnsById.get(column)!.channel ? `Channel ${columnsById.get(column)!.channel}` : `Source ${column}`}`}
                  value={columnsById.get(column)!.name} placeholder="Measurement name"
                  onClick={event => event.stopPropagation()} onContextMenu={event => event.stopPropagation()}
                  onKeyDown={event => { event.stopPropagation(); if (event.key === 'Enter') event.currentTarget.blur(); }}
                  onChange={event => onChange({ channel_names: { ...selection.channel_names, [column]: event.target.value } })} />
                {!columnsById.get(column)!.channel && column === selection.ambient_column && <span>(°C)</span>}
              </> : columnsById.get(column)!.heading.map((line, index) => <span key={index}>{line}</span>)}</span>
            {role(column) && <span className="temperature-source-role" title={role(column)}>{role(column)}</span>}</th>)}</tr></thead>
        <tbody>
          {rowWindow.topPadding > 0 && <tr aria-hidden="true" className="temperature-row-spacer"><td colSpan={grid.order.length + 1} style={{ height: rowWindow.topPadding }} /></tr>}
          {rows.map(row => <tr key={row} aria-rowindex={row - selection.start_row + 2} style={{ height: SOURCE_ROW_HEIGHT }}
            aria-selected={selectedRows.has(row)}
            aria-current={activeRow === row ? 'true' : undefined}
            aria-label={excludedRows.has(row) ? `${scanLabel(table, row)} · Excluded` : flaggedRows.has(row) ? `${scanLabel(table, row)} · Needs Review` : undefined}
            onClick={() => setActiveRow(row)} onFocus={() => setActiveRow(row)}
            onContextMenu={event => { if (!disabled) { event.preventDefault(); openRowMenu(row, { left: event.clientX, top: event.clientY }); } }}
            className={excludedRows.has(row) ? 'is-excluded-row' : flaggedRows.has(row) ? 'is-flagged-row' : ''}>
          <td className="temperature-row-selector"><input type="checkbox" aria-label={`Select ${scanLabel(table, row)}`} disabled={disabled} checked={selectedRows.has(row)}
            ref={element => { if (element) rowSelectors.current.set(row, element); else rowSelectors.current.delete(row); }}
            aria-haspopup="dialog" aria-expanded={menu?.kind === 'row' && menu.row === row}
            title={`${scanLabel(table, row)}${excludedRows.has(row) ? ' · Excluded' : flaggedRows.has(row) ? ' · Needs Review' : ''} · Right-click for row actions (Shift+F10)`}
            onChange={event => { closeMenu(); grid.toggleRow(row, event.target.checked,
              'shiftKey' in event.nativeEvent && event.nativeEvent.shiftKey === true); }}
            onKeyDown={event => {
              if (event.key === 'ContextMenu' || (event.key === 'F10' && event.shiftKey)) { event.preventDefault(); openRowMenu(row); }
              else if (event.key === ' ' && event.shiftKey) { event.preventDefault(); closeMenu(); grid.toggleRow(row, !selectedRows.has(row), true); }
            }} /></td>
          {grid.order.map(column => <td key={column} className={headerClass(column)} title={String(table.rows[row - 1]?.[column - 1] ?? '')}>
            {formatSourceReading(table.rows[row - 1]?.[column - 1] ?? null, columnsById.get(column)!.kind)}</td>)}</tr>)}
          {rowWindow.bottomPadding > 0 && <tr aria-hidden="true" className="temperature-row-spacer"><td colSpan={grid.order.length + 1} style={{ height: rowWindow.bottomPadding }} /></tr>}
        </tbody>
      </table></div>
    {menu?.kind === 'row' && <RowActions anchor={menu} root={menuRoot} selectedCount={grid.selectedRows.length}
      disabled={disabled} canExclude={grid.canExclude} onExclude={() => runAction(grid.exclude)} onClose={closeMenu} />}
    {menu?.kind === 'column' && <ColumnActions key={menu.column} anchor={menu} root={menuRoot}
      columns={grid.order.filter(column => grid.movable(column) && !grid.selectedColumns.includes(column)).map(column => columns.find(item => item.id === column)!)}
      selectedCount={grid.selectedColumns.length} disabled={disabled} canExclude={grid.canExclude} canRestore={grid.canRestore}
      onExclude={() => runAction(grid.exclude)} onRestore={() => runAction(grid.restore)} onMove={destination => runAction(() => grid.moveBefore(destination))} onClose={closeMenu} />}
  </section>;
}
