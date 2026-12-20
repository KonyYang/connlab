import { useId, useMemo, useRef, type ReactElement } from 'react';
import { createPortal } from 'react-dom';
import { UiIcon } from '../components/common/UiIcon';
import { PageBack } from '../components/layout/PageBack';
import { useTopBarActionsRoot } from '../components/layout/TopBarActionsContext';
import { incompleteSampleGroups } from '../features/temperature/sourceColumns';
import { sourceColumnOptions } from '../features/temperature/sourcePresentation';
import { reviewMessages, scanMessage } from '../features/temperature/sourceScan';
import { DataPreview } from '../features/temperature/DataPreview';
import { DataRegionCorrection } from '../features/temperature/DataRegionCorrection';
import { RiseChart, StageResults, DeratingChart, MAX_COLOR } from '../features/temperature/TemperatureCharts';
import { useTemperatureTool } from '../features/temperature/useTemperatureTool';
import { TestInfo } from '../features/temperature/TestInfo';
import { reportHumidityIssue } from '../features/temperature/reportInfo';
import { formatCurrent } from '../features/temperature/currentPrecision';
import { TemperatureWorkspace, useTemperatureWorkspace } from '../features/temperature/temperatureWorkspace';
import '../features/temperature/temperature.css';

export function TemperatureRisePage({ onBack }: { onBack: () => void }): ReactElement {
  return <TemperatureWorkspace onBack={onBack}><TemperatureRiseWorkspace /></TemperatureWorkspace>;
}

function TemperatureRiseWorkspace(): ReactElement {
  const workspace = useTemperatureWorkspace()!;
  const topBarRoot = useTopBarActionsRoot();
  const fileInput = useRef<HTMLInputElement>(null);
  const sampleHintId = useId();
  const tool = useTemperatureTool();
  const s = tool.state;
  const busy = Boolean(s.busy) || workspace.exiting;
  const currentDecimals = s.selection?.current_decimals ?? 0;
  const sampleGroupingIncomplete = s.selection ? incompleteSampleGroups(s.selection, s.channel_layout) : false;
  const extraStableCurrent = s.review?.stable_auxiliary_current_columns !== undefined
    ? s.review.stable_auxiliary_current_columns.length > 0
    : Boolean(s.channel_layout?.stable_current_columns.some(column => column !== s.selection?.current_column && column !== s.selection?.ambient_column));
  const review = useMemo(() => reviewMessages(s.table, s.review?.issues ?? [], currentDecimals), [s.table, s.review, currentDecimals]);
  const columns = useMemo(() => s.table && s.selection ? sourceColumnOptions(s.table, s.selection, s.channel_layout) : [],
    [s.table, s.selection?.header_row, s.selection?.ambient_column, s.selection?.current_column, s.selection?.temperature_columns, s.selection?.channel_names, s.channel_layout]);
  const ambientValid = columns.some(column => column.id === s.selection?.ambient_column && column.kind === 'temperature');
  const currentValid = columns.some(column => column.id === s.selection?.current_column && column.kind === 'current');
  const roleIssue = s.selection && (!ambientValid || !currentValid)
    ? `Choose ${[!ambientValid && 'Ambient Col. (temperature)', !currentValid && 'Current Col. (current)'].filter(Boolean).join(' and ')} to match the source units.`
    : null;
  const backButton = <PageBack to="Tools" label="Back To Tools" disabled={workspace.exiting}
    onBack={() => workspace.requestExit(tool.cancelPending)} />;
  const headerActions = <div className="temperature-header-actions" data-has-selection={Boolean(s.table && s.selection)}>
    {backButton}
    <div className="temperature-header-inputs">
      <div className="temperature-import-actions">
        <button type="button" className="temperature-load-initial-data" disabled={workspace.exiting} onClick={() => fileInput.current?.click()}><UiIcon name="tray-import" />Load Data</button>
        {s.file && s.table && <select className="temperature-sheet-select" aria-label="Sheet Name" title={s.file.name}
          value={s.table.sheet_name} disabled={busy} onChange={event => tool.load(s.file, event.target.value)}>
          {s.table.sheet_names.map(name => <option key={name}>{name}</option>)}
        </select>}
      </div>
      {s.file && s.table && <TestInfo info={tool.reportInfo} disabled={busy} onEdit={tool.editReportInfo} />}
    </div>
    <div className="temperature-primary-actions" role="group" aria-label="Data actions">
      <button type="button" className="primary-action" disabled={busy || !s.analysis || Boolean(reportHumidityIssue(tool.reportInfo.values.relative_humidity))} onClick={() => void tool.download()}><UiIcon name="download" />Download Excel</button>
      <button type="button" disabled={busy || !s.file || !s.confirmed || !s.analysis || Boolean(reportHumidityIssue(tool.reportInfo.values.relative_humidity))}
        title="Download a reviewed results package. In Report preparation, retain it as a Tools results package, then choose the project’s Matrix Group / Step. This does not publish a report."
        onClick={() => void tool.exportForReport()}><UiIcon name="file-export" />Export for Report</button>
    </div>
  </div>;
  return <section className="temperature-page" aria-label="Temperature Rise & Derating">
    {topBarRoot && createPortal(headerActions, topBarRoot)}
    {!topBarRoot && headerActions}
    <input ref={fileInput} type="file" hidden aria-label="Load Initial Data" accept=".xls,.xlsx,.xlsm,.csv"
      onChange={event => {
        const file = event.target.files?.[0];
        if (file) tool.load(file);
        event.target.value = '';
      }} />
    {s.file && <section className="temperature-panel temperature-initial">
      {!s.table && <button type="button" disabled={busy} onClick={() => tool.load(s.file)}><UiIcon name="refresh" />Retry Import</button>}
      {roleIssue && <p role="alert" className="temperature-error">{roleIssue}</p>}
      {s.table && s.region_issue && <DataRegionCorrection key={s.previewId} workspaceKey={s.previewId} table={s.table} message={s.region_issue}
        disabled={busy} onApply={tool.correctRegion} />}
      {s.table && s.selection && <>
        {s.channel_layout?.current_issue && !s.confirmed && <p className="temperature-hint">{s.channel_layout.current_issue}</p>}
        <DataPreview key={s.previewId} workspaceKey={s.previewId}
          table={s.table} selection={s.selection} layout={s.channel_layout} issues={s.review?.issues ?? []} onChange={tool.changeData} disabled={busy}
          dataParameters={<div className="temperature-preview-parameters" role="group" aria-label="Data parameters">
            <label className="temperature-source-column-field">Ambient Col.
              <select value={ambientValid ? s.selection.ambient_column : ''}
                title={columns.find(column => column.id === s.selection?.ambient_column)?.original}
                disabled={busy} onChange={event => tool.changeData({ ambient_column: Number(event.target.value) })}>
                {!ambientValid && <option value="" disabled>Choose Ambient Col.</option>}
                {columns.filter(column => column.kind === 'temperature').map(column =>
                  <option key={column.id} value={column.id} title={column.original}>{column.label}</option>)}
              </select>
            </label>
            <div className="temperature-current-settings">
              <label className="temperature-source-column-field">Current Col.
                <select value={currentValid ? s.selection.current_column : ''}
                  title={columns.find(column => column.id === s.selection?.current_column)?.original}
                  disabled={busy} onChange={event => tool.changeData({ current_column: Number(event.target.value) })}>
                  {!currentValid && <option value="" disabled>Choose Current Col.</option>}
                  {columns.filter(column => column.kind === 'current').map(column =>
                    <option key={column.id} value={column.id} title={column.original}>{column.label}</option>)}
                </select>
              </label>
              <label title="Decimal places used to round current readings">Decimals
                <input type="number" aria-label="Current Decimals" min="0" max="4" step="1" value={currentDecimals} disabled={busy}
                  onChange={event => {
                    const decimals = Number(event.target.value);
                    if (Number.isInteger(decimals) && decimals >= 0 && decimals <= 4) tool.changeData({ current_decimals: decimals });
                  }} />
              </label>
            </div>
            <div className="temperature-sample-settings">
              {s.selection.sample_count != null ? <div className="temperature-samples-field">
                <label>Samples
                  <input type="number" min="1" max="254" value={s.selection.sample_count} disabled={busy}
                    aria-describedby={sampleHintId}
                    onChange={event => tool.changeData({ sample_count: Number(event.target.value) })} />
                </label>
                <span id={sampleHintId} className="temperature-sample-tooltip" role="tooltip">
                  {sampleGroupingIncomplete ? 'Thermocouples per sample: pending'
                    : s.selection.thermocouples_per_sample === 1 ? '1 thermocouple per sample'
                    : `${s.selection.thermocouples_per_sample} thermocouples per sample`}
                </span>
              </div> : <label>Thermocouples/Sample
                <input type="number" min="1" max="254" value={s.selection.thermocouples_per_sample} disabled={busy}
                  onChange={event => tool.changeData({ thermocouples_per_sample: Number(event.target.value) })} />
              </label>}
              <button type="button" className="primary-action temperature-confirm-data" disabled={busy || s.confirmed || Boolean(roleIssue) || sampleGroupingIncomplete} onClick={() => void tool.confirm()}><UiIcon name="check" />Confirm Data</button>
              <StageResults points={s.analysis?.points} table={s.table} currentDecimals={currentDecimals} />
            </div>
          </div>} />
      </>}
    </section>}
    <div className="temperature-analysis-grid">
      <section className="temperature-panel" aria-label="Temperature Rise chart">
        <div className="temperature-analysis-header temperature-rise-header">
          <div className="temperature-actions">
            <button type="button" disabled={busy || !s.confirmed} onClick={() => void tool.analyze()}><UiIcon name="chart-rise" />T-rise</button>
            <label className="temperature-check"><input type="checkbox" checked={s.zeroIntercept} disabled={busy} onChange={event => tool.zeroIntercept(event.target.checked)} />Zero Intercept</label>
          </div>
          <div className="temperature-current-controls">
            <label>Target Rise (°C)
              <input type="number" min="0" step="any" value={s.targetRise} disabled={busy} onChange={event => tool.editParameter('targetRise', event.target.value)} />
            </label>
            <button type="button" aria-label="Calculate Current" disabled={busy || !s.maximum} onClick={() => void tool.current()}><UiIcon name="gauge" />Current</button>
            {s.current !== null && <output aria-label="Calculated Current" className="temperature-result temperature-current-result" style={{ color: MAX_COLOR }}>{formatCurrent(s.current, currentDecimals)} A</output>}
          </div>
        </div>
        {extraStableCurrent && !s.manualZeroIntercept &&
          <p className="temperature-hint">Extra stable current detected; Zero Intercept defaults off.</p>}
        {!s.confirmed && <p className="temperature-hint">Confirm Initial Data to generate the chart.</p>}
        {s.analysis?.warnings?.map(warning => <p key={warning} role="status" className="temperature-review-summary" tabIndex={0} title={warning}>{warning}</p>)}
        {s.analysis ? <RiseChart analysis={s.analysis} currentDecimals={currentDecimals} /> : <p className="temperature-chart-empty">The temperature-rise chart will appear here.</p>}
      </section>
      <section className="temperature-panel" aria-label="Derating chart">
        <div className="temperature-analysis-header">
          <button type="button" disabled={busy || !s.average || !s.zeroIntercept} onClick={() => void tool.derating()}><UiIcon name="chart-fall" />Derating</button>
          <div className="temperature-derating-fields">
            <label>Max work Temp (°C)<input type="number" min="0" step="any" value={s.maxTemperature} disabled={busy} onChange={event => tool.editParameter('maxTemperature', event.target.value)} /></label>
            <label>Step (°C)<input type="number" min="0" step="any" value={s.step} disabled={busy} onChange={event => tool.editParameter('step', event.target.value)} /></label>
            <label>Ambient Point (°C)<input type="number" min="0" step="any" value={s.ambientPoint} disabled={busy} onChange={event => tool.editParameter('ambientPoint', event.target.value)} /></label>
          </div>
        </div>
        {!s.zeroIntercept ? <p className="temperature-hint">Enable Zero Intercept, then select T-rise to use Derating.</p>
          : !s.average && <p className="temperature-hint">Select T-rise first.</p>}
        {s.derating ? <DeratingChart result={s.derating} currentDecimals={currentDecimals} /> : <p className="temperature-chart-empty">The Basic and 80% Derating curves will appear here.</p>}
      </section>
    </div>
    {Boolean(s.busy || s.error || s.confirmed || s.downloaded || review.length) && <footer className="temperature-footer"><div className="temperature-footer-status" aria-live="polite">
      {s.busy && <p role="status" title={s.busy}>{s.busy}</p>}
      {s.error && <p role="alert" className="temperature-error" title={scanMessage(s.table, s.error)}>{scanMessage(s.table, s.error)}</p>}
      {review.length > 0 && <section className={`temperature-review-summary${review.some(issue => issue.severity === 'error') ? ' has-errors' : ''}`}
        aria-label="Data Needs Review" tabIndex={0} title={review.map(issue => issue.message).join('\n')}>
        <span>Data Needs Review: </span>{review.map((issue, index) => <p key={index} className={issue.severity === 'error' ? 'temperature-error' : undefined}>{issue.message}</p>)}
      </section>}
      {s.confirmed && <p role="status" className="temperature-success" title="Data Confirmed">Data Confirmed</p>}
      {s.downloaded && <p role="status" className="temperature-success" title={s.downloaded}>{s.downloaded}</p>}
    </div></footer>}
  </section>;
}
